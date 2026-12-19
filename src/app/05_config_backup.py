    # =========================================================================================
    # --- CONFIG BACKUP & RESTORE (APP SIDE) ---
    # =========================================================================================
    CFGBAK_SHORT = {
        "app": "⚙️ App settings", "secrets": "🔑 Passwords & keys", "kopia": "📦 Kopia config",
        "rclone": "☁️ rclone remotes", "units": "🧩 User units", "scripts": "📜 Scripts",
        "ssh": "🖧 SSH config", "sshkeys": "🔐 SSH keys", "system": "🛡️ System (root)",
        "reference": "📄 Reference only", "history": "🗂 Changed files",
    }

    def _compose_cfgbak_pane(self) -> ComposeResult:
        with LazyPane(id="view-cfgbak", classes="view-pane"):
            yield Label(
                "Save everything backupmanager set up or relies on — rclone remotes, mounts, sync & backup jobs and "
                "their passwords, SSH keys & hosts, snapshot schedules — into one archive, and put it back after "
                "reinstalling your OS. Keep the archive OFF this computer (USB drive or a cloud remote) and encrypt "
                "it: it holds passwords and private keys. Needed even if your home folder is backed up: it's small, "
                "and it holds the passwords that open those backups — so keep a copy you can reach without them.",
                classes="hint",
            )
            with Horizontal(classes="toolbar"):
                yield Button("💾 Back Up Config Now…", variant="success", id="btn-cfgbak-create")
                yield Button("♻️ Restore Selected Backup…", variant="warning", id="btn-cfgbak-restore")
                yield Button("🗑 Delete Selected Backup…", variant="error", id="btn-cfgbak-delete")
                yield Button("🔍 Refresh the Backups List", variant="primary", id="btn-cfgbak-list")
                yield Button("🧹 Prune Old Backups…", id="btn-cfgbak-prune")
                yield Button("🔄 Rescan Files", id="btn-cfgbak-rescan")
                yield Button("📂 Look for Backups Elsewhere…", id="btn-cfgbak-browse")
                yield Button("🧰 Standalone Restore Script…", id="btn-cfgbak-kit")
            yield Label("", id="cfgbak-summary")
            yield DataTable(id="cfgbak-files-table")
            yield Label("📦 Config backups — looking…", classes="section-header", id="cfgbak-archives-label")
            yield DataTable(id="cfgbak-archives-table")
            yield Label("Scheduled config backups (user timers — optional passphrase, several destinations, "
                        "automatic rotation):", classes="section-header")
            with Horizontal(classes="toolbar"):
                yield Button("+ Add Schedule…", variant="success", id="btn-cfgbak-sched-add")
                yield Button("✏️ Edit…", variant="primary", id="btn-cfgbak-sched-edit")
                yield Button("▶ Run Now", variant="primary", id="btn-cfgbak-sched-run")
                yield Button("📜 Last Run", id="btn-cfgbak-sched-log")
                yield Button("🧹 Prune Now…", id="btn-cfgbak-sched-prune")
                yield Button("🛡 Also Back Up / Sync the Archives…", id="btn-cfgbak-sched-protect")
                yield Button("- Remove Selected Schedule", variant="error", id="btn-cfgbak-sched-del")
            yield DataTable(id="cfgbak-sched-table")

    def _cfgbak_source(self) -> str:      # the old Location / Folder row is gone: the default folder
        return LOCAL_SOURCE

    def _cfgbak_folder(self) -> str:
        return str(CFGBAK_DEFAULT_DIR)

    def _cfgbak_remote_folder(self, remote: str) -> str:
        """Where config backups live on a remote: the folder a schedule uses there, else the fixed name."""
        return next((d["folder"] for j in self.state.get("cfgbak_jobs", []) for d in j.get("dests", [])
                     if d["source"] == remote), CFGBAK_REMOTE_FOLDER)

    def refresh_cfgbak_page(self) -> None:
        self.query_one("#cfgbak-summary", Label).update("⏳ Looking for configuration files…")
        self._cfgbak_scan_worker()
        self._cfgbak_list_archives()
        self._refresh_cfgbak_schedules()

    @work(thread=True, exclusive=True, group="cfgbak-scan")
    def _cfgbak_scan_worker(self) -> None:
        entries = collect_config_files(self.state)
        self.call_from_thread(self._cfgbak_show_files, entries)

    def _cfgbak_show_files(self, entries: list[dict]) -> None:
        self.cfgbak_entries = entries
        t = self.query_one("#cfgbak-files-table", DataTable)
        t.clear()
        counts: dict[str, int] = {}
        total = 0
        for e in entries:
            counts[e["cat"]] = counts.get(e["cat"], 0) + 1
            total += e["size"]
            notes = []
            if e["cat"] in CFGBAK_SENSITIVE:
                notes.append("🔒 secret")
            if e.get("enabled") and e["enabled"] not in ("unknown",):
                notes.append(e["enabled"])
            if not e["readable"]:
                notes.append("needs sudo to read")
            t.add_row(self.CFGBAK_SHORT.get(e["cat"], e["cat"]), _portable_path(Path(e["path"])),
                      human_size(e["size"]), ", ".join(notes) or "-")
        parts = [f"{n} {self.CFGBAK_SHORT.get(c, c).split(' ', 1)[-1].lower()}" for c, n in counts.items()]
        self.query_one("#cfgbak-summary", Label).update(
            f"[bold]{len(entries)} file(s), {human_size(total)}[/bold] will be backed up: " + ", ".join(parts)
            if entries else "No configuration files found yet."
        )

    def _cfgbak_places(self) -> list[tuple[str, str]]:
        """Every place config backups are known to live: the Location / Folder at the top, the default folder,
        and every schedule's destinations."""
        places = [(LOCAL_SOURCE, str(CFGBAK_DEFAULT_DIR))] + list(getattr(self, "cfgbak_extra_places", [])) + \
            [tuple(x) for x in self.state.get("cfgbak_places", [])]
        for j in self.state.get("cfgbak_jobs", []):
            places += [(d["source"], d["folder"]) for d in j.get("dests", [])]
        if not self.state.get("cfgbak_jobs"):   # e.g. right after a reinstall: look on every remote too
            places += [(r["name"], CFGBAK_REMOTE_FOLDER) for r in self.remotes_list]
        seen, out = set(), []
        for src, folder in places:
            key = cfgbak_dest_label({"source": src, "folder": folder}).rstrip("/")
            if key not in seen and (src == LOCAL_SOURCE or shutil.which("rclone")):
                seen.add(key)
                out.append((src, folder))
        return out

    def _cfgbak_list_archives(self) -> None:
        t = self.query_one("#cfgbak-archives-table", DataTable)
        t.clear()
        self.cfgbak_archives = []
        places = self._cfgbak_places()
        self.set_status(f"🔍 Looking for config backups in {len(places)} location(s)…")
        self._cfgbak_list_worker(places)

    @work(thread=True, exclusive=True, group="cfgbak-list")
    def _cfgbak_list_worker(self, places: list[tuple[str, str]]) -> None:
        allx, errs = [], []
        for src, folder in places:
            where = cfgbak_dest_label({"source": src, "folder": folder})
            archives, err = list_config_backups(src, folder)
            if err and "doesn't exist" not in err:
                errs.append(f"{where}: {err}")
            for a in archives:
                a["where"], a["src"], a["folder"] = where, src, folder
                allx.append(a)
        self.call_from_thread(self._cfgbak_show_archives, places, allx, errs)

    def _cfgbak_show_archives(self, places: list, archives: list[dict], errs: list[str]) -> None:
        archives.sort(key=lambda a: (cfgbak_name_info(a["name"])["stamp"], a["where"]), reverse=True)
        self.cfgbak_archives = archives
        t = self.query_one("#cfgbak-archives-table", DataTable)
        t.clear()
        for a in archives:
            info = cfgbak_name_info(a["name"])
            t.add_row(a["name"], a["modified"], human_size(a["size"]), "🔒 yes" if a["name"].endswith(".gpg") else "no",
                      info["schedule"] or "— (made by hand)", a["where"])
        n_where = len({a["where"] for a in archives})
        try:
            self.query_one("#cfgbak-archives-label", Label).update(
                f"📦 {len(archives)} config backup(s) in {n_where} of {len(places)} location(s) — Enter on one to "
                "restore or delete it" + (f"   ⚠️ couldn't list: {'; '.join(errs)}" if errs else ""))
        except Exception:
            pass
        self.set_status(f"{len(archives)} config backup(s) found." + (f" Couldn't list {len(errs)} location(s)." if errs else ""))

    def _cfgbak_browse(self) -> None:
        """Add another folder to the backups list — a USB stick, or a remote after a reinstall."""
        opts = [("💻 A folder on this computer / USB drive", LOCAL_SOURCE)] + [
            (f"☁️ {r['name']} ({r['type']})", r["name"]) for r in self.remotes_list]

        def picked(v: dict | None) -> None:
            if not v:
                return
            src = v["src"]
            if src != LOCAL_SOURCE and not self.require_dep_ids(["rclone"], "Browse a remote"):
                return

            def chosen(path: str | None) -> None:
                if path is None:
                    return
                extra = getattr(self, "cfgbak_extra_places", [])
                if (src, path) not in extra:
                    extra.append((src, path))
                self.cfgbak_extra_places = extra
                self._cfgbak_list_archives()

            self.push_screen(FolderBrowserModal(src, "Local disk" if src == LOCAL_SOURCE else src,
                                                "" if src != LOCAL_SOURCE else str(HOME),
                                                title="📂 The folder holding the config backups", rooted=False, show_files=True), chosen)

        self.push_screen(FormModal("📂 Look for Backups Elsewhere", [
            {"kind": "note", "value": "The list already covers ~/backupmanager-config-backups and every schedule's "
                                      "destinations. Add another place — a USB stick, or a remote after reinstalling "
                                      "(set the remote up again first under Remotes & Discovery)."},
            {"kind": "select", "id": "src", "label": "Where?", "options": opts, "value": LOCAL_SOURCE}],
            "Browse ›", "primary"), picked)

    # --- back up ---
    def _cfgbak_create(self) -> None:
        entries = getattr(self, "cfgbak_entries", None)
        if not entries:
            self.set_status("Still scanning for configuration files — try again in a moment.")
            return
        counts: dict[str, int] = {}
        for e in entries:
            counts[e["cat"]] = counts.get(e["cat"], 0) + 1
        src_opts = [("💻 This computer / USB drive", LOCAL_SOURCE)] + [
            (f"☁️ {r['name']} ({r.get('type', '')})", r["name"]) for r in self.remotes_list]
        chosen: dict[str, str] = {}   # folder picked with 📂, per location

        def default_folder(src: str) -> str:
            return str(CFGBAK_DEFAULT_DIR) if src == LOCAL_SOURCE else self._cfgbak_remote_folder(src)

        def browse(modal) -> None:
            src = modal.collect().get("src") or LOCAL_SOURCE
            if src != LOCAL_SOURCE and not self.require_dep_ids(["rclone"], "Browse a remote"):
                return

            def picked(path: str | None) -> None:
                if path is None:
                    return
                chosen[src] = path
                modal.set_status("browse", f"→ {source_location(src, path)}")

            start = chosen.get(src, default_folder(src) if src == LOCAL_SOURCE else "")
            self.push_screen(FolderBrowserModal(src, "Local disk" if src == LOCAL_SOURCE else src, start,
                                                title="📂 Save the config backup in…", show_files=True, rooted=False), picked)

        fields: list[dict] = [
            {"kind": "select", "id": "src", "label": "Save to:", "options": src_opts, "value": LOCAL_SOURCE},
            {"kind": "button", "id": "browse", "label": "📂 Browse for the folder…",
             "status": f"→ {CFGBAK_DEFAULT_DIR} (default — on a remote: its {CFGBAK_REMOTE_FOLDER} folder)",
             "on_press": browse},
            {"kind": "note", "value": "[bold]Include:[/bold]"},
        ]
        for cat, label in CFGBAK_CATEGORIES:
            if counts.get(cat):
                fields.append({"kind": "checkbox", "id": f"cat-{cat}", "value": True,
                               "label": f"{label} — {counts[cat]} file(s)"})
        has_gpg = bool(gpg_binary())
        fields += [
            {"kind": "select", "id": "encrypt", "label": "Encryption:", "value": "gpg",
             "options": [("🔒 Encrypt with a passphrase (AES-256 via gpg) — recommended", "gpg"),
                         ("No encryption (anyone with the file can read your passwords & keys)", "none")]},
        ] + ([{"kind": "note", "value": "[bold]Your encrypted rclone remotes' passwords are in this backup[/bold] "
                                      "(rclone.conf only scrambles them) — encrypt it, or keep it somewhere private."}]
             if self._has_crypt_remotes() else []) + [
            {"kind": "input", "id": "pw1", "label": "Passphrase (you'll need it to restore — don't lose it):",
             "password": True},
            {"kind": "input", "id": "pw2", "label": "Passphrase again:", "password": True},
        ]
        if not has_gpg:
            fields.append({"kind": "note", "value": "[yellow]gpg isn't installed — choosing encryption will "
                                                    "offer to install it.[/yellow]"})
        fields.append({"kind": "note", "value": "[dim]A copy only on this computer is lost with it — a remote or "
                                                "a USB drive is safer.[/dim]"})

        def validate(v: dict) -> str | None:
            if not any(v.get(f"cat-{c}") for c in counts):
                return "Pick at least one thing to back up."
            if v["encrypt"] == "gpg":
                if len(v["pw1"]) < 8:
                    return "Use a passphrase of at least 8 characters."
                if v["pw1"] != v["pw2"]:
                    return "The two passphrases don't match."
            return None

        def go(v: dict | None) -> None:
            if v is None:
                return
            cats = {c for c in counts if v.get(f"cat-{c}")}
            src = v.get("src") or LOCAL_SOURCE
            folder = chosen.get(src) or default_folder(src)
            if src != LOCAL_SOURCE and not self.require_dep_ids(["rclone"], "Upload config backup"):
                return
            # remember a folder picked by hand, so the backups list keeps showing what's in it
            if (src, folder) != (src, default_folder(src)):
                known = self.state.setdefault("cfgbak_places", [])
                if [src, folder] not in known:
                    known.append([src, folder])
                    save_state(self.state)
            pw = v["pw1"] if v["encrypt"] == "gpg" else ""
            if pw and not self.require_dep_ids(["gpg"], "Encrypt config backup"):
                return
            self._cfgbak_sudo_first(cats)
            self.set_status("💾 Creating config backup…")
            self._cfgbak_create_worker(cats, folder, src, pw)

        self.push_screen(FormModal("💾 Back Up backupmanager Configuration", fields, "Create Backup",
                                   "success", validate), go)

    def _cfgbak_sudo_first(self, cats: set[str]) -> None:
        """Made by hand: ask for your password when a file only root can read is wanted (a plan's repository password) —
        without it the archive lacks it, and says so. (Root's job scripts can be made again: no question for those.)"""
        if ("secrets" in cats and self.state.get("backrest_jobs")) or any(
                e["root"] and not e["readable"] and e["cat"] in cats and not cfgbak_rebuildable(e)
                for e in getattr(self, "cfgbak_entries", None) or []):
            self._prime_sudo()

    @work(thread=True, exclusive=True, group="cfgbak-run")
    def _cfgbak_create_worker(self, cats: set[str], folder: str, src: str, pw: str) -> None:
        def progress(msg: str) -> None:
            self.call_from_thread(self.set_status, f"💾 {msg}")

        try:     # (the files as they are now: the page's list is from when it was opened, maybe without your password)
            ok, msg, where = create_config_backup(collect_config_files(self.state), cats, folder, src, pw, progress)
            outside = cfgbak_left_outside(self.state, cats)
        except Exception as e:  # noqa: BLE001 — a full disk: said, it ended the whole app
            ok, msg, where, outside = False, f"It stopped: {type(e).__name__}: {e}\nIs the disk (or /tmp) full?", "", []
        self.call_from_thread(self._cfgbak_created, ok, msg, where, bool(pw), outside, cats)

    def _cfgbak_created(self, ok: bool, msg: str, where: str, encrypted: bool, outside: list[str], cats: set[str]) -> None:
        if not ok:
            self.set_status(f"⚠️ Config backup failed: {msg}")
            self.push_screen(ResticSnapshotsModal("Config Backup Failed", msg))
            return
        self.set_status(f"✅ Config backup saved: {where} ({msg})")
        self._cfgbak_list_archives()
        self.push_screen(ResticSnapshotsModal("Config Backup Saved", "\n".join([
            f"Saved {msg} to:", f"  {where}", "",
            *(["⚠️ NOT in it — password files and SSH keys that your jobs or logins use from outside backupmanager's own folder. "
               "Keep a copy of them too, or those backups can't be opened on a new computer:", *[f"  • {x}" for x in outside], ""]
              if outside else []),
            "🔒 Encrypted with your passphrase." if encrypted else
            "⚠️ NOT encrypted — it contains passwords and private keys. Store it somewhere safe." if cats & {"secrets", "sshkeys", "rclone"}
            else "🔓 Not encrypted. You left out passwords and keys, but it still names your folders, computers and users.",
            "",
            "To restore after reinstalling your OS:",
            "  1. Install backupmanager again (see the README) and start it.",
            "  2. Copy this archive to the new system, or reconnect the cloud remote it's on once",
            "     with 'rclone config'.",
            "  3. Open 🛟 Backups → Config Backup & Restore, pick the folder, select the backup",
            "     and press ♻️ Restore Selected Backup.",
        ])))

    # --- restore ---
    def _cfgbak_delete_clicked(self) -> None:
        arch = self._table_row("cfgbak-archives-table", getattr(self, "cfgbak_archives", []))
        if not arch:
            self._result("Delete a backup", False, "Select a backup in the 📦 list first (🔍 List if it's empty).")
            return
        loc = arch["location"]

        def go() -> None:
            if is_rclone_remote(loc):
                rc, out = _run_quiet(["rclone", "deletefile", loc], timeout=120)
                ok, err = rc == 0, out.strip()[-300:]
                if not ok and re.search(r"not found|doesn't exist|does not exist", out, re.I):
                    ok, err = True, ""   # already gone (deleted elsewhere)
            else:
                try:
                    Path(loc).unlink(missing_ok=True)
                    ok, err = True, ""
                except OSError as e:
                    ok, err = False, str(e.strerror or e)
            self._cfgbak_list_archives()
            self._result("Delete a backup", ok, f"Deleted {arch['name']}." if ok else f"Couldn't delete {loc}: {err}")

        self._confirm("🗑 Delete this config backup?",
                      f"[bold]{arch['name']}[/bold]\n{loc}\n\nThis can't be undone.", "Delete", go)

    def _cfgbak_restore_clicked(self) -> None:
        arch = self._table_row("cfgbak-archives-table", getattr(self, "cfgbak_archives", []))
        if not arch:
            self.set_status("Pick the folder holding your backup, press 🔍 Refresh the Backups List, then select one.")
            return
        remote = is_rclone_remote(arch["location"])
        if remote and not self.require_dep_ids(["rclone"], "Download config backup"):
            return
        if arch["name"].endswith(".gpg"):
            self._cfgbak_ask_passphrase(arch)
        else:
            self.set_status("📦 Opening backup…")
            self._cfgbak_load_worker(arch, "")

    def _cfgbak_ask_passphrase(self, arch: dict, note: str = "") -> None:
        if not self.require_dep_ids(["gpg"], "Decrypt config backup"):
            return

        def got_pw(v: dict | None) -> None:
            if v is not None:
                self.set_status("🔓 Decrypting backup…")
                self._cfgbak_load_worker(arch, v["pw"])

        fields: list[dict] = []
        if note:
            fields.append({"kind": "note", "value": note})
        fields.append({"kind": "input", "id": "pw", "label": "Passphrase for this backup:", "password": True})
        self.push_screen(FormModal(f"🔒 {arch['name']} is password-protected", fields, "Open Backup", "primary",
                                   lambda v: None if v["pw"] else "Enter the passphrase."), got_pw)

    @work(thread=True, exclusive=True, group="cfgbak-run")
    def _cfgbak_load_worker(self, arch: dict, pw: str) -> None:
        manifest, blobs, plan, err = None, {}, [], ""
        try:
            with tempfile.TemporaryDirectory(prefix="bm-cfgrestore-") as td:
                os.chmod(td, 0o700)
                tar_path, err = fetch_config_backup(arch["location"], Path(td), pw)
                if tar_path:
                    manifest, blobs, err = read_config_backup(tar_path)
                    if manifest:
                        try:     # (a hand-made or damaged entry: said, never a crash in the middle of a recovery)
                            plan = plan_config_restore(manifest, blobs)
                        except Exception as e:  # noqa: BLE001
                            manifest, plan, err = None, [], f"This config backup's list of files is damaged ({e}) — try an older backup."
        except Exception as e:  # noqa: BLE001 — no room to unpack it, say: said, never the end of the app in a recovery
            manifest, plan, err = None, [], f"It couldn't be opened: {type(e).__name__}: {e}\nIs the disk (or /tmp) full?"
        self.call_from_thread(self._cfgbak_show_plan, arch, manifest, plan, err)

    def _cfgbak_show_plan(self, arch: dict, manifest: dict | None, plan: list[dict], err: str) -> None:
        if err == CFGBAK_NEEDS_PASSPHRASE:
            self._cfgbak_ask_passphrase(arch, "This archive is encrypted even though its name doesn't end in .gpg.")
            return
        if err.startswith("Wrong passphrase"):
            self.set_status(f"⚠️ {err}")
            self._cfgbak_ask_passphrase(arch, f"[red]{err}[/red] Try again.")
            return
        if not manifest:
            self.set_status(f"⚠️ {err}")
            self.push_screen(ResticSnapshotsModal("Can't Open Config Backup", err))
            return
        self.set_status(f"Opened {arch['name']} — choose what to restore.")
        by_cat: dict[str, list[dict]] = {}
        for it in plan:
            by_cat.setdefault(it["cat"], []).append(it)
        fields: list[dict] = [{"kind": "note", "value":
            f"Backup of [bold]{manifest.get('hostname', '?')}[/bold] (user {manifest.get('user', '?')}), "
            f"made {manifest.get('created', '?')} by backupmanager {manifest.get('app_version', '?')}."}]
        if manifest.get("home") and manifest["home"] != str(HOME):
            fields.append({"kind": "note", "value": f"Your home folder changed ({manifest['home']} → {HOME}); "
                                                    "paths inside restored files will be updated to match."})
        if manifest.get("skipped"):
            fields.append({"kind": "note", "value": f"[yellow]{len(manifest['skipped'])} file(s) couldn't be read "
                                                    "when this backup was made and aren't in it.[/yellow]"})
        rebuilt = [str(x.get("path", "")) for x in manifest.get("rebuilt") or [] if isinstance(x, dict)]
        if rebuilt:
            fields.append({"kind": "note", "value": f"{len(rebuilt)} root job script(s) weren't copied (the backup ran "
                                                    "without your password) — they're made again from your settings "
                                                    "after the restore (🔄 Rewrite All Job Files)."})
        fields.append({"kind": "note", "value": "[bold]Restore:[/bold]"})
        for cat, label in CFGBAK_CATEGORIES:
            items = by_cat.get(cat)
            if not items:
                continue
            n = {s: sum(1 for i in items if i["status"] == s) for s in ("new", "changed", "same", "refused")}
            bits = [f"{n['new']} new"] if n["new"] else []
            if n["changed"]:
                bits.append(f"{n['changed']} will replace a different version")
            if n["same"]:
                bits.append(f"{n['same']} already identical")
            if n["refused"]:
                bits.append(f"{n['refused']} refused (unsafe path)")
            if cat == "reference":
                bits = [f"saved to {CFGBAK_REFERENCE_DIR} for you to compare by hand"]
            fields.append({"kind": "checkbox", "id": f"cat-{cat}", "value": True,
                           "label": f"{label} — " + ", ".join(bits)})
        fields += [
            {"kind": "checkbox", "id": "keep_bak", "value": True,
             "label": "Keep a .bak-<date> copy of every file that gets replaced"},
            {"kind": "checkbox", "id": "reenable", "value": True,
             "label": "Turn back on mounts, timers & services — the ones that were enabled when the backup was made"},
        ]
        if any(i.get("root") and i["cat"] != "reference" for i in plan):
            fields.append({"kind": "note", "value": "System files are written with sudo — you may be asked for "
                                                    "your password in the terminal."})
        tag = {"new": "NEW    ", "changed": "REPLACE", "same": "SAME   ", "refused": "REFUSED", "reference": "REF    "}
        fields.append({"kind": "text", "value": "\n".join(
            f"{tag.get(i['status'], i['status'])}  {i['path']}" for i in plan)})

        def validate(v: dict) -> str | None:
            return None if any(v.get(f"cat-{c}") for c in by_cat) else "Pick at least one thing to restore."

        def go(v: dict | None) -> None:
            if v is None:
                return
            cats = {c for c in by_cat if v.get(f"cat-{c}")}
            needs_root = any(i.get("root") and i["cat"] in cats and i["cat"] != "reference"
                             and i["status"] in ("new", "changed") for i in plan)
            note = ""
            if needs_root:
                if not self.require_dep_ids(["sudo"], "Restore system files"):
                    return
                if not self._prime_sudo():
                    cats.discard("system")
                    note = "sudo wasn't available, so the system files were skipped."
            self.set_status("♻️ Restoring configuration…")
            self._cfgbak_rebuilt = rebuilt if "app" in cats else []
            self._cfgbak_apply_worker(plan, cats, v["keep_bak"], v["reenable"], note)

        self.push_screen(FormModal(f"♻️ Restore {arch['name']}", fields, "Restore Selected", "warning",
                                   validate, agree=True), go)

    @work(thread=True, exclusive=True, group="cfgbak-run")
    def _cfgbak_apply_worker(self, plan: list[dict], cats: set[str], keep_bak: bool, reenable: bool,
                             note: str) -> None:
        def progress(msg: str) -> None:
            self.call_from_thread(self.set_status, f"♻️ {msg}")

        # Every file is written first; units are re-enabled only after that (inside apply_config_restore).
        # (the settings as they were, taken now: any save of this window while files are put back mixes the restored ones in)
        before = copy.deepcopy(self.state)
        rep = apply_config_restore(plan, cats, keep_bak, reenable, progress)
        self.call_from_thread(self._cfgbak_restored, rep, cats, note, before, reenable)

    def _cfgbak_restored(self, rep: dict, cats: set[str], note: str, before: dict | None = None, reenable: bool = True) -> None:
        # (the programs the timers run are written now from this running version — bm-alert.py over the archive's
        # older copy, backupmanager.py's copy (never in an archive) — so restored jobs send their alerts at once)
        install_alert_helper()
        with contextlib.suppress(Exception):   # (check-ins on: bm-checkin.sh written from the restored settings)
            cc = checkin_cfg()
            if cc["kind"] != "off":
                checkin_install(cc)
        if self.state.get("cfgbak_jobs") or self.state.get("monitors") or any(
                self.state.get(k) for k in ("restic_jobs", "backup_jobs", "backrest_jobs", "syncs")):
            install_job_script_copy()
        if "app" in cats and any(p.startswith(_portable_path(STATE_FILE)) for p in rep["written"]):
            before = self.state if before is None else before
            self.state = cfgbak_keep_local_trust(cfgbak_keep_secrets(load_state(), before), before)
            # (jobs made after that backup: their scripts and timers went on running while the app didn't know them any more)
            kept = cfgbak_keep_newer_jobs(self.state, before)
            if kept:
                rep.setdefault("notes", []).append("kept, because they aren't in that backup (remove the ones you don't want): " + ", ".join(kept))
            save_state(self.state)
            self.set_timer(3.0, lambda: self._settings_format_check(after_restore=True))
            # Crontab lines aren't files we can restore, so re-create every sync job's trigger.
            jobs = [j for j in self.state.get("syncs", []) if j.get("trigger") != "cron-root"]
            off = []
            here = {x.get("id"): x for x in before.get("syncs") or [] if isinstance(x, dict)}
            # (root runs it here, you did in that backup: root's timer has to go, or both run it)
            sudo = not any((here.get(j.get("id")) or {}).get("trigger") == "cron-root" for j in jobs) or self._prime_sudo()
            for j in jobs:
                # ("Turn back on…" unticked: what didn't run here before doesn't start either — paused, ready to be resumed)
                if not reenable and j.get("trigger") in ("realtime", "cron-user") and not j.get("paused") and \
                        not any(x.get("id") == j.get("id") and not x.get("paused") for x in before.get("syncs") or []):
                    j["paused"] = True
                    off.append(sync_name(j))
                was = here.get(j.get("id")) or {}
                if sync_on_cron(j) and j.get("trigger") == "cron-user" and not shutil.which("crontab") and was.get("trigger") != "cron-root":
                    continue
                if was.get("trigger") != "cron-root":
                    # (what it was here until now, so a two-way sync that was something else meanwhile starts afresh, which deletes nothing)
                    ok, msg = apply_sync_job(self.state, j, {**j, **{k: was.get(k) for k in ("source", "dest", "dests", "mode")}})
                else:
                    ok, msg = apply_sync_job(self.state, j, copy.deepcopy(was)) if sudo else (False, "sudo wasn't given")
                    if not ok and (not sudo or j["id"] not in SYNC_TORN_DOWN):     # (root's is still in place: shown as that)
                        j.clear()
                        j.update(copy.deepcopy(was))
                        msg = f"stays as it was here (root runs it), because root's schedule couldn't be taken away: {msg}"
                if not ok:
                    rep["enable_failed"].append(f"sync job {j['id']}: {msg}")
                elif j.get("trigger") in ("realtime", "cron-user") and not j.get("paused"):
                    rep["enabled"].append(f"sync job {j['id']} ({SYNC_TRIGGER_SHORT[j['trigger']]})")
            if off:
                rep.setdefault("notes", []).append("paused, as you chose not to turn things on (Enter on it › ▶ Resume): " + ", ".join(off))
            if any(j.get("trigger") == "cron-root" for j in self.state.get("syncs", [])):
                rep.setdefault("root_left", []).append("root-scheduled sync jobs: open each one with Edit and Save "
                                                       "to reinstall it (needs sudo)")
            if any(j.get("trigger") == "cron-root" for j in self.state.get("syncs", [])) or \
                    self.state.get("replications") or self.state.get("backrest_jobs") or self.state.get("snapshot_jobs"):
                rep.setdefault("root_left", []).append("jobs root runs (replication, Backrest plans, root-scheduled syncs, "
                                                       "snapshots): 🩺 Setup Doctor › 🔄 Rewrite All Job Files (needs sudo) "
                                                       "puts back root's own copies of their keys and the 📮 alert outbox")
            save_state(self.state)
        self.refresh_all()
        self.refresh_cfgbak_page()
        missing = self._deps_missing_for_state()
        lines = [f"✅ Restored {len(rep['written'])} file(s); {rep['same']} were already identical."]
        if rep["baks"]:
            lines.append(f"   Replaced files were kept as *.bak-<date> next to the originals ({rep['baks']}).")
        if note:
            lines.append(f"⚠️ {note}")
        for title, key in (("❌ Failed", "failed"), ("⛔ Refused (path not allowed)", "refused")):
            if rep[key]:
                lines += ["", f"{title}:"] + [f"   {x}" for x in rep[key]]
        if rep.get("through_links"):
            lines += ["", "🔗 Links kept: put back in the file each one leads to:"] + [f"   {x}" for x in rep["through_links"]]
        if rep["reference"]:
            lines += ["", "📄 Saved for reference only (compare by hand, never applied automatically):"] + [
                f"   {x}" for x in rep["reference"]]
        if rep["enabled"]:
            lines += ["", "▶️ Turned back on:"] + [f"   {x}" for x in rep["enabled"]]
        if rep["skipped_enable"]:
            lines += ["", "⏸️ Not turned on yet (missing tool):"] + [f"   {x}" for x in rep["skipped_enable"]]
        for title, key in (("ℹ️ Jobs on this computer", "notes"), ("🔐 Still to do for the jobs root runs", "root_left")):
            if rep.get(key):
                lines += ["", f"{title}:"] + [f"   {x}" for x in rep[key]]
        if rep["enable_failed"]:
            lines += ["", "⚠️ Couldn't turn on:"] + [f"   {x}" for x in rep["enable_failed"]]
        rebuilt = getattr(self, "_cfgbak_rebuilt", []) if "app" in cats else []
        self._cfgbak_rebuilt = []
        if rebuilt:
            lines += ["", "🔧 Not in this backup — made again from your settings by 🩺 Setup Doctor › 🔄 Rewrite All "
                      "Job Files (asked next; their timers fail until then):"] + [f"   {x}" for x in rebuilt]
        if missing:
            lines += ["", "🧰 Your restored setup needs tools that aren't installed yet: " + ", ".join(missing),
                      "   Close this window to see the install command. Afterwards, use Start on the Mounts",
                      "   page / Toggle Timer on the backup pages for anything listed under 'Not turned on yet'."]
        self.set_status(f"✅ Config restore finished: {len(rep['written'])} file(s) restored.")

        def after(_=None) -> None:
            if missing:
                self.check_utility_dependencies(silent_if_ok=True, force_prompt=True, dep_ids_override=missing,
                                                label_override="Restored configuration")
            elif rebuilt:
                self._doctor_rewrite_all()

        self.push_screen(ResticSnapshotsModal("Config Restore Report", "\n".join(lines)), after)

    def _deps_missing_for_state(self) -> list[str]:
        """Tools needed by the jobs in the (restored) state that aren't installed."""
        views: list[str] = []
        st = self.state
        if st.get("mounts"):
            views.append("view-mounts")
        if st.get("syncs"):
            views.append("view-syncs")
        if st.get("restic_jobs"):
            views.append("view-restic")
        for j in st.get("backup_jobs", []):
            eng = BACKUP_ENGINES.get(j.get("engine", ""))
            if eng:
                views.append(eng["view"])
        for j in st.get("snapshot_jobs", []):
            views.append("view-zfs-snap" if j.get("fs") == "zfs" else "view-btrfs-snap")
        if st.get("ssh_hosts"):
            views.append("view-ssh")
        if st.get("clonezilla_locations"):
            views.append("view-clonezilla")
        ids: list[str] = []
        for v in dict.fromkeys(views):
            for d in self._deps_for_view(v):
                if d not in ids:
                    ids.append(d)
        return [d["id"] for d in scan_dependencies(dep_ids=ids) if not d["installed"]] if ids else []

    # --- scheduled config backups ---
    def _cfgbak_jobs(self) -> list[dict]:
        return self.state.setdefault("cfgbak_jobs", [])

    def _refresh_cfgbak_schedules(self) -> None:
        try:
            t = self.query_one("#cfgbak-sched-table", DataTable)
        except Exception:
            return
        t.clear()
        for j in self._cfgbak_jobs():
            st = read_cfgbak_status(j)
            last = f"{'✅' if st.get('ok') and not st.get('warned') else '⚠️'} {st['time']}" if st.get("time") else "never"
            rot = []
            if j.get("keep"):
                rot.append(f"newest {j['keep']}")
            if j.get("max_days"):
                rot.append(f"≤{j['max_days']} days")
            dests = ", ".join(cfgbak_dest_label(d) for d in j.get("dests", []))
            timer = run_systemctl_user("is-active", f"{cfgbak_unit_base(j)}.timer")[1] or "inactive"
            t.add_row(j["name"], dests[:60] + ("…" if len(dests) > 60 else ""), j["schedule"],
                      " / ".join(rot) or "keep all", "🔒 yes" if j.get("encrypt") else "no", last,
                      f"● {timer}" if timer == "active" else f"○ {timer}")

    def _cfgbak_sched_selected(self) -> dict | None:
        j = self._table_row("cfgbak-sched-table", self._cfgbak_jobs())
        if not j:
            self.set_status("Select a scheduled config backup first.")
        return j

    def _cfgbak_sched_form(self, cur: dict | None, mode: str | None = None) -> None:
        """Two kinds of schedule: 💻 on this computer (+ optional copies elsewhere), or ☁️ straight to remote(s)
        (+ an optional copy on this computer). Either way one run builds the archive once and saves it to every
        destination itself — no extra sync job needed."""
        if mode is None:
            if cur is not None:
                has_remote = any(d["source"] != LOCAL_SOURCE for d in cur.get("dests", []))
                mode = cur.get("mode") or ("remote" if has_remote and not any(
                    d["source"] == LOCAL_SOURCE and d["folder"] == str(CFGBAK_DEFAULT_DIR) for d in cur["dests"])
                    else "local")
            else:
                self.push_screen(FormModal("⏱️ New Scheduled Config Backup", [
                    {"kind": "note", "value": "Where should the backups go?"},
                    {"kind": "select", "id": "mode", "label": "", "value": "local", "options": [
                        (f"💻 On this computer ({CFGBAK_DEFAULT_DIR}) — optionally also copied to remotes / other "
                         "folders", "local"),
                        ("☁️ Straight to a remote (or several) — optionally also a copy on this computer", "remote")]},
                ], "Next ›", "primary"), lambda v: self._cfgbak_sched_form(None, v["mode"]) if v else None)
                return
        entries = getattr(self, "cfgbak_entries", None) or []
        counts: dict[str, int] = {}
        for e in entries:
            counts[e["cat"]] = counts.get(e["cat"], 0) + 1
        cur_cats = set(cur.get("cats", [])) if cur else None
        remotes = [r["name"] for r in self.remotes_list]
        # (one rclone doesn't list now — a locked config, a time-out — keeps its box: without it, saving dropped the copy there, unsaid)
        unlisted = list(dict.fromkeys(d["source"] for d in (cur or {}).get("dests", [])
                                      if d["source"] != LOCAL_SOURCE and d["source"] not in remotes))
        remotes += unlisted
        cur_remote = {d["source"]: d["folder"] for d in (cur or {}).get("dests", []) if d["source"] != LOCAL_SOURCE}
        cur_local = [d["folder"] for d in (cur or {}).get("dests", []) if d["source"] == LOCAL_SOURCE]
        fields: list[dict] = [
            {"kind": "note", "value": "Backs up the chosen settings on a schedule, copies the archive to every "
                                      "destination you tick, then deletes that job's older archives there so "
                                      "versions don't pile up. Backups you make by hand are never rotated."},
        ]
        if not cur:
            fields.append({"kind": "input", "id": "name", "label": "Schedule name (slug):", "value": "nightly"})
        fields.append({"kind": "note", "value": "[bold]Include:[/bold]"})
        for cat, label in CFGBAK_CATEGORIES:
            n = counts.get(cat, 0)
            if n or (cur_cats and cat in cur_cats):
                fields.append({"kind": "checkbox", "id": f"cat-{cat}", "label": f"{label} — {n} file(s) now",
                               "value": (cat in cur_cats) if cur_cats is not None else cat != "reference"})
        primary_local = next((f for f in cur_local if f == str(CFGBAK_DEFAULT_DIR)), None) or \
            (cur_local[0] if (cur_local and mode == "local") else str(CFGBAK_DEFAULT_DIR))
        if mode == "local":
            fields += [
                {"kind": "note", "value": "[bold]💻 Saved on this computer in:[/bold]"},
                {"kind": "input", "id": "primary", "label": "Folder:", "value": primary_local},
                {"kind": "note", "value": "[bold]Also copy every new backup to[/bold] (optional — a copy only on "
                                          "this computer is lost with it). On a remote it goes into a folder called "
                                          f"[bold]{CFGBAK_REMOTE_FOLDER}[/bold]; 📂 picks where — e.g. a Seafile "
                                          "library:"},
            ]
        else:
            fields.append({"kind": "note", "value": "[bold]☁️ Save to these remotes[/bold] (at least one). The "
                                                    f"archives go into a folder called [bold]{CFGBAK_REMOTE_FOLDER}"
                                                    "[/bold] (created if needed); 📂 picks where it lives — e.g. a "
                                                    "Seafile library:"})
        # where the fixed folder lives on each remote ('' = the remote's top level)
        base_for: dict[str, str] = {}
        for r in remotes:
            f = cur_remote.get(r, "").strip("/")
            base_for[r] = f[:-len(CFGBAK_REMOTE_FOLDER)].strip("/") if f.endswith(CFGBAK_REMOTE_FOLDER) else f

        def where(r: str) -> str:
            return source_location(r, "/".join(x for x in (base_for[r], CFGBAK_REMOTE_FOLDER) if x))

        def browse(i: int, r: str):
            def press(modal) -> None:
                def chosen(path: str | None) -> None:
                    if path is None:
                        return
                    path = path.strip("/")
                    if path.endswith(CFGBAK_REMOTE_FOLDER):   # picked the backups folder itself
                        path = path[:-len(CFGBAK_REMOTE_FOLDER)].strip("/")
                    base_for[r] = path
                    modal.set_status(f"rb-{i}", f"→ {where(r)}")
                    try:
                        modal.query_one(f"#f-rem-{i}", Checkbox).value = True
                    except Exception:
                        pass

                self.push_screen(FolderBrowserModal(r, r, base_for[r],
                                                    title=f"📂 Where should {CFGBAK_REMOTE_FOLDER} go?", rooted=False, show_files=True),
                                 chosen)
            return press

        for i, r in enumerate(remotes):
            fields.append({"kind": "checkbox", "id": f"rem-{i}", "label": f"☁️ {r}" + (
                "  ⚠️ not in your rclone config now" if r in unlisted else ""), "value": r in cur_remote})
            fields.append({"kind": "button", "id": f"rb-{i}", "label": "📂 Choose library / folder…",
                           "status": f"→ {where(r)}", "on_press": browse(i, r)})
        fields += [
            {"kind": "note", "value": "[dim]Seafile: the top level holds libraries — pick one with 📂. If you don't "
                                      "and a new library can't be created, the folder goes into an existing library "
                                      "(My Library if you have it) and the schedule is updated to match.[/dim]"},
        ]
        if mode == "remote":
            fields.append({"kind": "checkbox", "id": "defdir",
                           "value": cur is None or str(CFGBAK_DEFAULT_DIR) in cur_local,
                           "label": f"💻 Also keep a copy in {CFGBAK_DEFAULT_DIR} on this computer "
                                    "(on by default — untick to opt out)"})
        fields += [
            {"kind": "paths", "id": "local", "label": "Other local folders — USB drive, second disk… (optional):",
             "value": [f for f in cur_local if f not in (str(CFGBAK_DEFAULT_DIR), primary_local)]},
            {"kind": "note", "value": "[dim]A local folder on a separate drive is skipped (and reported) while that "
                                      "drive isn't mounted, instead of filling the empty mount-point folder.[/dim]"},
            {"kind": "select", "id": "encrypt", "label": "Password protection:",
             "value": "gpg" if (cur is None or cur.get("encrypt")) else "none",
             "options": [("🔒 Encrypt with a passphrase (AES-256 via gpg) — recommended", "gpg"),
                         ("No password (anyone with the file can read your passwords & keys)", "none")]},
            {"kind": "input", "id": "pw1", "password": True,
             "label": "Passphrase" + (" (leave blank to keep the current one):" if cur and cur.get("encrypt")
                                       else " — you'll be asked for it when restoring:")},
            {"kind": "input", "id": "pw2", "label": "Passphrase again:", "password": True},
            {"kind": "note", "value": "[dim]A timer can't ask you for the passphrase, so it's stored readable only "
                                      f"by you in {CFGBAK_PASS_DIR}. Keep your own copy too: you need it to "
                                      "restore after a reinstall.[/dim]"},
            {"kind": "select", "id": "sched-preset", "label": "Schedule Preset:",
             "options": [o for o in SCHEDULE_PRESETS if o[1] != "manual"],
             "value": "CUSTOM" if cur else "*-*-* 02:00:00"},
            {"kind": "input", "id": "sched-custom", "label": "Systemd OnCalendar Expression:",
             "value": cur["schedule"] if cur else "*-*-* 02:00:00"},
            {"kind": "input", "id": "keep", "label": "Rotation: keep the newest N per destination (0 = no limit):",
             "value": str(cur.get("keep", 14)) if cur else "14"},
            {"kind": "input", "id": "max_days", "label": "Rotation: delete archives older than N days (0 = never):",
             "value": str(cur.get("max_days", 90)) if cur else "90"},
            {"kind": "note", "value": "[dim]The newest archive is never deleted, whatever the rotation says.[/dim]"},
            *alert_fields(self.state, cur, "this config backup (only failures are reported)"),
        ]
        if not linger_enabled():
            fields.append({"kind": "note", "value": "[yellow]User timers only run while you're logged in. On a "
                                                    "server, run 'sudo loginctl enable-linger $USER' so this runs "
                                                    "when nobody is logged in.[/yellow]"})
        existing = {j["name"] for j in self._cfgbak_jobs() if j is not cur}

        def collect(v: dict) -> list[dict]:
            dests = [{"source": r, "folder": "/".join(x for x in (base_for[r], CFGBAK_REMOTE_FOLDER) if x)}
                     for i, r in enumerate(remotes) if v.get(f"rem-{i}")]
            # (a second folder on the same remote has no box of its own: it stays as long as that remote does)
            dests += [dict(d) for d in (cur or {}).get("dests", []) if d["source"] != LOCAL_SOURCE and d["folder"] != cur_remote.get(d["source"])
                      and any(x["source"] == d["source"] for x in dests)]
            was = {d["folder"]: d.get("mount") or "" for d in (cur or {}).get("dests", []) if d["source"] == LOCAL_SOURCE}
            first = ""
            if mode == "local" and v.get("primary", "").strip():
                first = os.path.expanduser(v["primary"].strip())
            elif mode == "remote" and v.get("defdir"):
                first = str(CFGBAK_DEFAULT_DIR)
            if first:
                if first == str(CFGBAK_DEFAULT_DIR):
                    CFGBAK_DEFAULT_DIR.mkdir(parents=True, exist_ok=True)
                dests.insert(0, {"source": LOCAL_SOURCE, "folder": first, "mount": cfgbak_dest_mount(first) or was.get(first, "")})
            for f in v.get("local") or []:
                f = os.path.expanduser(f.strip())
                if f and f != first:
                    dests.append({"source": LOCAL_SOURCE, "folder": f, "mount": cfgbak_dest_mount(f) or was.get(f, "")})      # (its drive may be out right now)
            return dests

        def validate(v: dict) -> str | None:
            if not cur:
                name = sanitize_slug(v.get("name", ""))
                if not name:
                    return "Give the schedule a name."
                if name in existing:
                    return f"A scheduled config backup named '{name}' already exists."
            if not any(v.get(f"cat-{c}") for c, _ in CFGBAK_CATEGORIES):
                return "Pick at least one thing to back up."
            if mode == "remote" and not any(v.get(f"rem-{i}") for i in range(len(remotes))):
                return "Tick at least one remote (or go back and choose 'On this computer')."
            if mode == "local" and not v.get("primary", "").strip():
                return "Give the folder on this computer."
            dests = collect(v)
            if not dests:
                return "Tick at least one remote or add a local folder."
            for d in dests:
                if d["source"] == LOCAL_SOURCE:
                    if not os.path.isabs(d["folder"]):
                        return f"{d['folder']}: use a full path (starting with /)."
                    if not os.path.isdir(d["folder"]):
                        return f"{d['folder']} doesn't exist — create it (or plug the drive in) first."
                    if not os.access(d["folder"], os.W_OK):
                        return f"You can't write to {d['folder']}."
            if v["encrypt"] == "gpg":
                keeping = cur and cur.get("encrypt") and not v["pw1"] and not v["pw2"]
                if not keeping:
                    if len(v["pw1"]) < 8:
                        return "Use a passphrase of at least 8 characters."
                    if v["pw1"] != v["pw2"]:
                        return "The two passphrases don't match."
            if not v.get("sched-custom") or v["sched-custom"].lower() == "manual":
                return "Enter an OnCalendar schedule."
            if oncalendar_problem(v["sched-custom"]):
                return oncalendar_problem(v["sched-custom"])
            try:
                keep, days = int(v.get("keep") or 0), int(v.get("max_days") or 0)
            except ValueError:
                return "Rotation values must be whole numbers."
            if keep < 0 or days < 0:
                return "Rotation values can't be negative."
            if not keep and not days:
                return "Set at least one rotation limit, or archives will pile up forever."
            return None

        def save(v: dict | None) -> None:
            if v is None:
                return
            dests = collect(v)
            mine = {cfgbak_dest_label(d).rstrip("/") for d in dests}
            shared = [(j, d) for j in self._cfgbak_jobs() if j is not cur for d in j.get("dests", [])
                      if cfgbak_dest_label(d).rstrip("/") in mine]
            if shared:
                where_ = sorted({cfgbak_dest_label(d) for _j, d in shared})
                fields_ = [
                    {"kind": "note", "value": "[yellow]⚠️ Another schedule already saves config backups to the same "
                                              "place:[/yellow]\n" + "\n".join(
                                                  f"• {cfgbak_dest_label(d)} — schedule '{j['name']}'" for j, d in shared)},
                    {"kind": "select", "id": "fix", "label": "What should happen?", "value": "mine",
                     "options": [("Remove it from THIS schedule (the other one keeps backing up there)", "mine"),
                                 ("Remove it from the OTHER schedule(s) (this one takes over)", "theirs"),
                                 ("Keep both — each schedule only rotates its own archives there", "both")]},
                ]

                def fixed(f: dict | None) -> None:
                    if not f:
                        return
                    if f["fix"] == "mine":
                        if len(where_) >= len(mine):
                            self._result("Nothing left to save to", False, "Every destination of this schedule is "
                                         "already used by another schedule — pick another destination, or choose to "
                                         "remove it from the other schedule.")
                            return
                        v["_drop"] = where_
                    elif f["fix"] == "theirs":
                        for j in {id(j): j for j, _d in shared}.values():
                            left = [d for d in j["dests"] if cfgbak_dest_label(d) not in where_]
                            if left:
                                j["dests"] = left
                                write_cfgbak_job_units(j)
                            else:
                                self._result(f"Schedule '{j['name']}'", False, f"'{j['name']}' had no other "
                                             "destination left, so it was kept as is — remove or edit it yourself.")
                    v["_shared_ok"] = True
                    save(v)

                if not v.get("_shared_ok"):
                    self.push_screen(FormModal("⚠️ Shared destination", fields_, "Continue", "warning"), fixed)
                    return
            if v["encrypt"] == "gpg" and not self.require_dep_ids(["gpg"], "Encrypt scheduled config backups"):
                return
            if any(d["source"] != LOCAL_SOURCE for d in collect(v)) and \
                    not self.require_dep_ids(["rclone"], "Upload config backups"):
                return
            job = cur if cur is not None else {"name": sanitize_slug(v["name"])}
            job.update({
                "mode": mode,
                "cats": [c for c, _ in CFGBAK_CATEGORIES if v.get(f"cat-{c}")],
                "dests": [d for d in collect(v) if cfgbak_dest_label(d) not in v.get("_drop", [])],
                "encrypt": v["encrypt"] == "gpg", "schedule": v["sched-custom"].strip(),
                "keep": int(v.get("keep") or 0), "max_days": int(v.get("max_days") or 0),
                "alert": v.get("alert", ""), "alert_extras": bool(v.get("alert_extras", True)),
            })
            if job["encrypt"] and v["pw1"]:
                save_cfgbak_passphrase(job, v["pw1"])
            elif not job["encrypt"]:
                cfgbak_pass_file(job).unlink(missing_ok=True)
            old_local = set(cur_local)
            if cur is None:
                self._cfgbak_jobs().append(job)
            save_state(self.state)
            ok, msg = write_cfgbak_job_units(job)
            self._refresh_cfgbak_schedules()
            self.set_status(f"✅ {msg}" if ok else f"❌ {msg}")
            remote_dests = [cfgbak_dest_label(d) for d in job["dests"] if d["source"] != LOCAL_SOURCE]
            if ok and remote_dests:
                self.set_status(f"📂 Checking {len(remote_dests)} remote folder(s)…")
                self.run_worker(lambda: self._cfgbak_check_remote_folders(remote_dests, job), thread=True,
                                group="cfgbak-remote-check")
            new_local = [d["folder"] for d in job["dests"] if d["source"] == LOCAL_SOURCE and d["folder"] not in old_local]
            # only worth asking when every copy stays on this computer (no remote destination), and not again
            # after "No thanks"; 🛡 Also Back Up / Sync the Archives… is always there for later
            if ok and mode == "local" and not remote_dests and len(job["dests"]) == 1 and \
                    not job.get("protect_declined") and cur is None:
                self.notify("Tip: Edit the schedule and tick a remote under 'Also copy every new backup to' — a "
                            "copy only on this computer is lost with it.", title="Config backup", timeout=12)

        title = (f"✏️ Edit Scheduled Config Backup '{cur['name']}'" if cur else "⏱️ New Scheduled Config Backup") + \
            (" — 💻 on this computer" if mode == "local" else " — ☁️ straight to remotes")
        self.push_screen(FormModal(title, fields, "Save Schedule", "success", validate), save)

    def _cfgbak_check_remote_folders(self, locs: list[str], job: dict | None = None) -> None:
        notes, bad = [], False
        for loc in locs:
            ok, err, used = ensure_remote_folder(loc)
            if ok and used != loc:
                notes.append(f"✅ {used} — Seafile wouldn't create a new library for {loc}, so the folder was made "
                             "inside an existing library; the schedule now uses it")
                for d in (job or {}).get("dests", []):
                    if d["source"] != LOCAL_SOURCE and cfgbak_dest_label(d) == loc:
                        d["folder"] = used.split(":", 1)[1]
                self.call_from_thread(save_state, self.state)
                self.call_from_thread(self._refresh_cfgbak_schedules)
            else:
                notes.append(f"✅ {loc} — ready" if ok else f"❌ {err}")
            bad = bad or not ok
        self.call_from_thread(self._result, "Config backup destinations", not bad,
                              ("The remote folders are ready (created where they didn't exist)." if not bad else
                               "A remote folder isn't usable — edit the schedule and change the folder.")
                              + "\n\n" + "\n".join(notes))

    # --- config backups: also include the archives in a backup job or sync them to a remote ---
    def _cfgbak_covered_by(self, folder: str) -> list[str]:
        out = []
        for kind, j in [("restic", j) for j in self.state.get("restic_jobs", [])] + \
                [(j.get("engine", "borg"), j) for j in self.state.get("backup_jobs", [])]:
            if any(_inside(folder, src) for src in job_sources(j)):
                out.append(f"{kind} job {j['name']}")
        for j in self.state.get("backrest_jobs", []):
            if any(_inside(folder, m["host"]) for m in j.get("maps", [])):
                out.append(f"Backrest plan {j['name']}")
        for j in self.state.get("syncs", []):
            if _inside(folder, j.get("source", "")):
                out.append(f"sync {j.get('label') or j['id']}")
        return out

    def _cfgbak_add_to_br(self, cfg: dict, folder: str, name: str) -> None:
        """A Backrest plan backs up container paths: show the folder at a new path inside the backup's private
        mount namespace, like its other folders."""
        bj = next((j for j in self.state.get("backrest_jobs", []) if j["name"] == name), None)
        if not bj or not self._prime_sudo():
            return
        if any(_inside(folder, m["host"]) for m in bj.get("maps", [])):
            self._result("Already included", True, f"{folder} is already backed up by the Backrest plan '{name}'.")
            return
        snap, i = "/backupmanager-config-backups", 2
        while any(m["snap"] == snap for m in bj["maps"]) or snap in bj["paths"]:
            snap, i = f"/backupmanager-config-backups-{i}", i + 1
        prev = json.loads(json.dumps(bj))
        bj["maps"].append({"host": folder.rstrip("/"), "snap": snap})
        bj["paths"].append(snap)
        ok, msg = install_br_job(bj, None)
        if not ok:
            left = br_put_back(bj, prev)
            msg += f"\n\n{left}" if left else ""
        else:
            cfg.setdefault("protected_by", []).append(f"Backrest plan {name}")
        save_state(self.state)
        self.refresh_all()
        self._result("Config archives → Backrest plan", ok,
                     (f"Added {folder} to the Backrest plan '{name}'." + (
                         "" if bj.get("real_paths") else
                         f" In its snapshots it appears as {snap} (next to "
                         f"{', '.join(prev['paths'][:3])}{'…' if len(prev['paths']) > 3 else ''}).") + "\n\n"
                      "Because the plan's list of folders changed, its next run reads every file once to compare "
                      "(it doesn't upload them again) — that run takes longer than usual. Backrest itself, if it "
                      "still runs, doesn't know about this folder.") if ok else f"Couldn't update the plan: {msg}")

    def _cfgbak_protect(self, job: dict | None, asked: bool, folders: list[str] | None = None) -> None:
        if not job:
            return
        locals_ = folders or [d["folder"] for d in job.get("dests", []) if d["source"] == LOCAL_SOURCE]
        if not locals_:
            if asked:
                self._result("Nothing to add", True,
                             f"'{job['name']}' only saves to remotes — the archives are already off this computer. "
                             "Add a local folder to the schedule (Edit) if you also want them in a backup or sync job.")
            return
        covered = {f: self._cfgbak_covered_by(f) for f in locals_}
        if not asked and all(covered.values()):
            return   # already backed up / synced — nothing to offer
        opts = [("🔁 Create a sync job that copies it to a remote (one-way mirror, follows the rotation)", "sync")]
        for j in self.state.get("restic_jobs", []):
            opts.append((f"➕ Add it to the restic job '{j['name']}' ({j['repo']})", f"job:restic:{j['name']}"))
        for j in self.state.get("backup_jobs", []):
            e = j.get("engine", "borg")
            opts.append((f"➕ Add it to the {e} job '{j['name']}' ({j['repo']})", f"job:{e}:{j['name']}"))
        for j in self.state.get("backrest_jobs", []):
            opts.append((f"➕ Add it to the ⟵ Backrest plan '{j['name']}' ({_no_login(j['uri'])})", f"job:backrest:{j['name']}"))
        opts.append(("No thanks", "none"))
        remotes = [r["name"].rstrip(":") for r in self.remotes_list]
        m = re.match(r"^\*-\*-\* (\d\d):(\d\d)", job.get("schedule", ""))
        after = f"{int(m.group(2))} {(int(m.group(1)) + 1) % 24} * * *" if m else "30 4 * * *"
        scheds = [(f"Daily, an hour after the config backup ({after})", after)] + \
            [x for x in SYNC_SCHEDULES if x[1] != after]
        lines = [f"• {f}" + (f" — already covered by {', '.join(covered[f])}" if covered[f] else "") for f in locals_]
        fields = [
            {"kind": "note", "value": f"[bold]{job['name']}[/bold] saves config archives only on this computer:\n"
                                      + "\n".join(lines) + "\n\nIf this computer's disk dies, they go with it — and "
                                      "they're what you need to set everything up again. Also keep a copy elsewhere?"
                                      + ("" if asked else "\n[dim](Asked once — later: ≡ Actions → 🛡 Also Back Up / "
                                                          "Sync the Archives…)[/dim]")},
        ]
        if len(locals_) > 1:
            fields.append({"kind": "select", "id": "folder", "label": "Folder:", "value": locals_[0],
                           "options": [(f, f) for f in locals_]})
        fields += [
            {"kind": "select", "id": "how", "label": "How?", "options": opts,
             "value": "none" if all(covered.values()) else ("sync" if remotes else opts[-1][1])},
            {"kind": "note", "value": "[bold]For a sync job:[/bold]"},
        ]
        if remotes:
            fields += [{"kind": "select", "id": "remote", "label": "Remote:", "options": [(r, r) for r in remotes],
                        "value": remotes[0]},
                       {"kind": "input", "id": "rpath", "label": "Folder on the remote:", "value": CFGBAK_REMOTE_FOLDER,
                        "browse": browse_on_remote("remote")},
                       {"kind": "select", "id": "when", "label": "When:", "options": scheds, "value": after}]
        else:
            fields.append({"kind": "note", "value": "[dim]No rclone remotes yet — set one up on Remotes & Discovery "
                                                    "to sync there.[/dim]"})

        def validate(v: dict) -> str | None:
            if v["how"] == "sync" and not remotes:
                return "There's no rclone remote to sync to yet."
            return None

        def go(v: dict | None) -> None:
            if v and v["how"] == "none" and not asked:
                job["protect_declined"] = True   # don't offer again on later saves
                save_state(self.state)
            if not v or v["how"] == "none":
                return
            folder = v.get("folder") or locals_[0]
            if v["how"] == "sync":
                dest = join_location(v["remote"] + ":", v.get("rpath", "").strip().strip("/") or CFGBAK_REMOTE_FOLDER)
                res = {"label": f"config-backups-{job['name']}", "webhook": "", "source": folder.rstrip("/"),
                       "dest": dest, "mode": "oneway", "tool": "rclone", "trigger": "cron-user",
                       "schedule": v["when"], "create_marker": True, "download_hash": False, "watch": "path1",
                       "settle_seconds": "", "max_wait_seconds": "", "bisync_poll_seconds": ""}
                set_sync_dests(res, [dest])   # (one place, even with a comma in its name)

                def saved(sj: dict, ok: bool, msg: str) -> None:      # (after its own questions: cancelled there, nothing is said or linked)
                    cfg = next((j for j in self.state.get("cfgbak_jobs", []) if j.get("name") == job["name"]), job)
                    cfg.setdefault("linked_syncs", []).append(sj["id"])
                    cfg.setdefault("protected_by", []).append(f"sync → {sj['dest']}")
                    save_state(self.state)
                    self._result("Config archives → sync job", ok,
                                 (f"Created the sync job '{sj['label']}': {sj['source']} → {sj['dest']}"
                                  + (f", {sj['schedule']}" if sj.get("trigger") == "cron-user" else "") +
                                  ", and also right after every run of the config backup. It mirrors the folder, so the rotation "
                                  "applies on the remote too.\n\nIt's on the Real-time Sync & Jobs page — ▶ Sync this job now to "
                                  "send the first copy.") if ok else
                                 f"The sync job '{sj['label']}' is in the list, but it couldn't be set up, so nothing is copied yet:\n\n{msg}\n\n"
                                 "Put that right, then open the job with ✏️ Edit and save it.")
                self._save_sync_job({**res, "_saved": saved}, None)
                return
            _x, kind, name = v["how"].split(":", 2)
            if kind == "backrest":
                self._cfgbak_add_to_br(job, folder, name)
                return
            key = "restic_jobs" if kind == "restic" else "backup_jobs"
            bj = next((j for j in self.state.get(key, []) if j["name"] == name and
                       (kind == "restic" or j.get("engine") == kind)), None)
            if not bj:
                return
            srcs = job_sources(bj)
            if any(_inside(folder, x) for x in srcs):
                self._result("Already included", True, f"{folder} is already backed up by the {kind} job '{name}'.")
                return
            bj["sources"] = srcs + [folder.rstrip("/")]
            bj["source"] = bj["sources"][0]
            ensure_sync_marker(folder, self.state.get("mounts", []), create_folder=True)
            ok, msg = (generate_restic_backup_files(bj, self.state) if kind == "restic"
                       else generate_engine_backup_files(bj, self.state))
            job.setdefault("protected_by", []).append(f"{kind} job {name}")
            save_state(self.state)
            self.refresh_all()
            self._result("Config archives → backup job", ok,
                         (f"Added {folder} to the {kind} job '{name}' — its next run backs up the config archives "
                          "too (with versions, so even rotated-away archives stay restorable from older snapshots)."
                          if ok else f"Couldn't update the {kind} job '{name}': {msg}"))

        self.push_screen(FormModal("🛡 Also protect the config backups", fields, "Apply", "success", validate), go)

    def _cfgbak_sched_run(self) -> None:
        j = self._cfgbak_sched_selected()
        if not j:
            return
        self._cfgbak_sudo_first(set(j.get("cats") or []))
        self.set_status(f"💾 Running scheduled config backup '{j['name']}'…")
        self._cfgbak_sched_run_worker(j)

    @work(thread=True, exclusive=True, group="cfgbak-run")
    def _cfgbak_sched_run_worker(self, job: dict) -> None:
        ok, lines = run_config_backup_safely(job, self.state,
                                             log=lambda m: self.call_from_thread(self.set_status, f"💾 {m}"))
        self.call_from_thread(self._cfgbak_sched_ran, job, ok, lines)

    def _cfgbak_sched_ran(self, job: dict, ok: bool, lines: list[str]) -> None:
        self._refresh_cfgbak_schedules()
        self._home_health_refresh()   # the sync jobs table on the home page
        self._cfgbak_list_archives()
        stored = [ln.strip()[2:].strip() for ln in lines if ln.startswith("✅ ")]
        head = [f"Schedule: {job['name']}",
                "Stored in:" + ("".join(f"\n  • {x}" for x in stored) if stored else " (nowhere — see below)"), ""]
        self._result(f"Config backup '{job['name']}'", ok, "\n".join(head + lines))

    def _cfgbak_sched_log(self) -> None:
        j = self._cfgbak_sched_selected()
        if not j:
            return
        st = read_cfgbak_status(j)
        self._show_text(f"Last run of '{j['name']}'",
                        "\n".join(st.get("log", [])) if st else "This schedule hasn't run yet.")

    def _cfgbak_sched_remove(self) -> None:
        j = self._cfgbak_sched_selected()
        if not j:
            return

        linked = cfgbak_linked_syncs(self.state, j)

        def go() -> None:
            remove_cfgbak_job_units(j)
            self.state["cfgbak_jobs"] = [x for x in self._cfgbak_jobs() if x is not j]
            gone = self._remove_sync_jobs_quietly(linked)
            save_state(self.state)
            self._refresh_cfgbak_schedules()
            self._home_health_refresh()
            self._result("Schedule removed", True, f"Removed the scheduled config backup '{j['name']}'."
                         + (f"\nAlso removed its sync job(s): {', '.join(gone)}." if gone else "")
                         + "\nArchives it already made are kept.")

        self._confirm(f"Remove scheduled config backup '{j['name']}'?",
                      "The timer and its stored passphrase are removed"
                      + (f", and the sync job(s) made for it ({', '.join(x.get('label') or x['id'] for x in linked)})"
                         if linked else "") + ". Archives it already made are kept.",
                      "Remove", go)

    def _remove_sync_jobs_quietly(self, jobs: list[dict]) -> list[str]:
        gone = []
        for sj in jobs:
            if sj.get("trigger") == "cron-root" and not self._prime_sudo():
                continue
            if take_down_sync_job(self.state, sj)[0]:   # (root still running it: stays listed)
                gone.append(sj.get("label") or sj["id"])
        if gone:
            self.refresh_all()
        return gone

    def _cfgbak_orphan_check(self) -> None:
        """Sync jobs made for a config backup schedule that no longer exists: offer to remove them."""
        names = {j["name"] for j in self.state.get("cfgbak_jobs", [])}
        linked_ids = {i for j in self.state.get("cfgbak_jobs", []) for i in j.get("linked_syncs") or []}
        orphans = [sj for sj in self.state.get("syncs", []) if (sj.get("label") or "").startswith("config-backups-")
                   and sj["label"][len("config-backups-"):] not in names and sj.get("id") not in linked_ids]
        if not orphans or self.state.get("cfgbak_orphans_asked") == sorted(o["id"] for o in orphans):
            return
        self.state["cfgbak_orphans_asked"] = sorted(o["id"] for o in orphans)
        save_state(self.state)

        def go() -> None:
            gone = self._remove_sync_jobs_quietly(orphans)
            save_state(self.state)
            self._home_health_refresh()
            self._result("Leftover sync jobs removed", True, "Removed: " + ", ".join(gone) + ". No files were deleted.")

        self._confirm("🧹 Leftover sync job(s)",
                      "These sync jobs were made for config backup schedules that no longer exist:\n"
                      + "\n".join(f"• {o.get('label')} — {o['source']} → {o['dest']}" for o in orphans)
                      + "\n\nRemove them? Their script and cron entry go; no files are deleted.", "Remove", go,
                      "warning")

    def _cfgbak_sched_prune(self) -> None:
        j = self._cfgbak_sched_selected()
        if not j:
            return
        if not (j.get("keep") or j.get("max_days")):
            self.set_status("This schedule has no rotation limits — edit it to set some.")
            return
        self.set_status(f"🧹 Checking what rotation would delete for '{j['name']}'…")
        self._cfgbak_prune_preview_worker([(d["source"], d["folder"]) for d in j.get("dests", [])],
                                          int(j.get("keep") or 0), int(j.get("max_days") or 0), j["name"],
                                          f"'{j['name']}' archives")

    def _cfgbak_prune_folder(self) -> None:
        arch = self._table_row("cfgbak-archives-table", getattr(self, "cfgbak_archives", []))
        src, folder = (arch["src"], arch["folder"]) if arch and arch.get("src") else (LOCAL_SOURCE, str(CFGBAK_DEFAULT_DIR))
        if src != LOCAL_SOURCE and not self.require_dep_ids(["rclone"], "Prune config backups"):
            return
        fields = [
            {"kind": "note", "value": f"Delete old config backups of [bold]{cfgbak_host()}[/bold] in "
                                      f"[bold]{source_location(src, folder)}[/bold]. Backups of other computers "
                                      "in the same folder are left alone — but older archives carry only the "
                                      "computer's name: those of another one with the same name look the same. "
                                      "You'll see the list before anything is deleted."},
            {"kind": "select", "id": "scope", "label": "Which backups:", "value": "manual",
             "options": [("Ones made by hand (💾 Back Up Config Now)", "manual"),
                         ("All of this computer's backups, including scheduled ones", "all")]},
            {"kind": "input", "id": "keep", "label": "Keep the newest N (0 = no limit):", "value": "10"},
            {"kind": "input", "id": "max_days", "label": "Delete ones older than N days (0 = never):", "value": "0"},
            {"kind": "note", "value": "[dim]The newest backup is always kept.[/dim]"},
        ]

        def validate(v: dict) -> str | None:
            try:
                keep, days = int(v["keep"] or 0), int(v["max_days"] or 0)
            except ValueError:
                return "Use whole numbers."
            if keep < 0 or days < 0 or not (keep or days):
                return "Set at least one limit above 0."
            return None

        def go(v: dict | None) -> None:
            if v is None:
                return
            self.set_status("🧹 Checking which backups would be deleted…")
            self._cfgbak_prune_preview_worker([(src, folder)], int(v["keep"] or 0), int(v["max_days"] or 0),
                                              "" if v["scope"] == "manual" else None, "old config backups")

        self.push_screen(FormModal("🧹 Prune Old Config Backups", fields, "Show What Would Go", "warning",
                                   validate, agree=True), go)

    @work(thread=True, exclusive=True, group="cfgbak-run")
    def _cfgbak_prune_preview_worker(self, places: list[tuple[str, str]], keep: int, days: int,
                                     tag: str | None, what: str) -> None:
        report = []
        for src, folder in places:
            gone, kept, errs = prune_config_backups(src, folder, keep, days, tag, dry_run=True)
            report.append((src, folder, gone, kept, errs))
        self.call_from_thread(self._cfgbak_prune_confirm, report, keep, days, tag, what)

    def _cfgbak_prune_confirm(self, report: list, keep: int, days: int, tag: str | None, what: str) -> None:
        lines, total = [], 0
        for src, folder, gone, kept, errs in report:
            lines.append(f"[bold]{source_location(src, folder)}[/bold] — keep {len(kept)}, delete {len(gone)}")
            lines += [f"   🗑 {n}" for n in gone[:15]] + ([f"   … and {len(gone) - 15} more"] if len(gone) > 15 else [])
            lines += [f"   [yellow]⚠️ {e}[/yellow]" for e in errs]
            total += len(gone)
        if not total:
            self.set_status("🧹 Nothing to prune.")
            self._show_text("Nothing to Prune", "\n".join(
                l.replace("[bold]", "").replace("[/bold]", "") for l in lines) or "No matching backups found.")
            return

        def go() -> None:
            self.set_status(f"🧹 Deleting {total} old config backup(s)…")
            self._cfgbak_prune_apply_worker([(s_, f_) for s_, f_, *_ in report], keep, days, tag)

        self._confirm(f"Delete {total} {what}?", "\n".join(lines), f"Delete {total}", go)

    @work(thread=True, exclusive=True, group="cfgbak-run")
    def _cfgbak_prune_apply_worker(self, places: list[tuple[str, str]], keep: int, days: int,
                                   tag: str | None) -> None:
        n, errors = 0, []
        for src, folder in places:
            gone, _, errs = prune_config_backups(src, folder, keep, days, tag)
            n += len(gone)
            errors += errs
        self.call_from_thread(self._cfgbak_pruned, n, errors)

    def _cfgbak_pruned(self, n: int, errors: list[str]) -> None:
        self._cfgbak_list_archives()
        self.set_status(f"✅ Deleted {n} old config backup(s)." + (f" {len(errors)} problem(s)." if errors else ""))
        if errors:
            self._show_text("Some Backups Weren't Deleted", "\n".join(errors))

    def _cfgbak_kit(self) -> None:
        try:
            p = write_restore_kit(HOME)
        except OSError as e:
            self._result("🧰 Restore script", False, f"Couldn't write it: {e}")
            return
        self._result("🧰 Standalone restore script", True,
                     f"Saved {p}.\n\n"
                     "It rebuilds everything from a config backup with plain bash — no backupmanager needed:\n"
                     f"    bash {RESTORE_KIT_NAME} /path/to/backupmanager-config-….tar.gz[.gpg]\n\n"
                     "1. unpacks it (asks for the passphrase if encrypted)\n"
                     "2. installs rclone / restic / borg / fuse with the package manager\n"
                     "3. puts back rclone remotes, repository passwords, scripts, systemd units, SSH config & keys\n"
                     "4. adds the fstab and crontab lines that are missing (shows them first)\n"
                     "5. turns the timers and mounts back on, as they were\n"
                     "6. optionally (--data) restores your files from the newest backup of each job\n\n"
                     "Every config backup already gets a copy next to it, and one inside it. Keep one on a USB "
                     "stick with your newest config backup and your passphrase written down — that's a full "
                     "rebuild without this program.\nOptions: --yes (don't ask), --data, --dry-run (just show).")

    def _handle_cfgbak_button(self, bid: str) -> bool:
        handlers = {
            "btn-cfgbak-create": self._cfgbak_create,
            "btn-cfgbak-restore": self._cfgbak_restore_clicked,
            "btn-cfgbak-delete": self._cfgbak_delete_clicked,
            "btn-cfgbak-list": self._cfgbak_list_archives,
            "btn-cfgbak-rescan": self.refresh_cfgbak_page,
            "btn-cfgbak-browse": self._cfgbak_browse,
            "btn-cfgbak-prune": self._cfgbak_prune_folder,
            "btn-cfgbak-kit": self._cfgbak_kit,
            "btn-cfgbak-sched-add": lambda: self._cfgbak_sched_form(None),
            "btn-cfgbak-sched-edit": lambda: self._cfgbak_sched_form(j) if (j := self._cfgbak_sched_selected()) else None,
            "btn-cfgbak-sched-run": self._cfgbak_sched_run,
            "btn-cfgbak-sched-log": self._cfgbak_sched_log,
            "btn-cfgbak-sched-prune": self._cfgbak_sched_prune,
            "btn-cfgbak-sched-del": self._cfgbak_sched_remove,
            "btn-cfgbak-sched-protect": lambda: self._cfgbak_protect(self._cfgbak_sched_selected(), True),
        }
        h = handlers.get(bid)
        if h:
            h()
            return True
        return False

    # --- Restic: extra backup destinations ---
    def _restic_destinations_selected(self) -> None:
        job = self._table_row("restic-table", self.state.get("restic_jobs", []))
        if job:
            self._open_restic_destinations(job)

    def _open_restic_destinations(self, job: dict) -> None:
        self._open_destinations("restic", job)

    def _job_password_file(self, kind: str, name: str, repo: str, slug: str, custom: str, typed: str, make: bool) -> str:
        """The file with a job's password, written when one was typed or is to be made. name: the job whose main place this is ("" for
        a new destination). "" when it couldn't be written (said): the file that was there is untouched."""
        try:
            slug, custom, left = own_password_file(self.state, kind, name, repo, slug, custom, typed)
            path = ensure_restic_password_file(slug, custom_pass_file=custom, raw_password=typed, generate_if_missing=make)
            if left:
                if kind == "tar":      # (its next run takes the new password for its check file: changed on purpose)
                    put_file(path.with_name(path.name + ".changed"), f"{left}\n", None)
                self.notify(f"{left} also opens another backup, so it stays as it is. The password you typed is in a file of its own: {path}",
                            title="🔑 Password file", timeout=15)
            return str(path)
        except OSError as e:
            self._result("🔑 Password file", False, f"The password couldn't be stored, so nothing was saved: {e.strerror or e}")
            return ""

    def _regenerate_job(self, kind: str, job: dict) -> tuple[bool, str]:
        if kind == "restic":
            return generate_restic_backup_files(job, self.state)
        if kind == "backrest":
            return install_br_job(job, None)
        return generate_engine_backup_files(job, self.state)

    def _release_held(self, job: dict, kind: str = "restic") -> None:
        """🔓 A backup set aside when many files were suddenly gone: cleaned up like the others again."""
        script = SCRIPTS_DIR / f"restic-backup-{job['name']}.sh"

        def go() -> None:
            if kind != "restic":      # (a note of this job's own, nothing in the repository)
                left = []
                for f in kept_notes(kind, job):
                    try:
                        f.unlink()
                    except OSError as e:
                        left.append(f"{f}: {e.strerror or e}")
                self._result("🔓 Release the backup", not left, "Not everywhere. " + "\n".join(left) if left else
                             "It's treated like every other backup again: the next clean-up may remove it, by your keep numbers.")
                self.refresh_all()
                return

            def done(res: tuple[int, str]) -> None:
                rc, out = res
                self._result("🔓 Release the backup", rc == 0, "It's treated like every other backup again: the next clean-up may remove it, by your "
                             "keep numbers." if rc == 0 else "Not everywhere. " + "\n".join(out.strip().splitlines()[-4:]))
                self.refresh_all()
            self._in_background(lambda: _run_quiet([str(script), "--release-held"], timeout=3600), done, "⏳ Releasing the backup that was set aside…")
        self._confirm("🔓 Release the backup set aside?",
                      f"Many files of '{job['name']}' were suddenly gone, so the backup from before was set aside: cleaning up "
                      f"{'never removes it' if kind in ('restic', 'tar') else 'waits for 30 days'}. "
                      "Release it only when you know the files went on purpose, or you have them back. Nothing is deleted now.",
                      "Release It", go, variant="warning")

    def _skipped_folders_menu(self, kind: str, job: dict) -> None:
        """📂 A folder of the job that its runs skip for now: what to do about it, one by one."""
        after = adv_value(job, "away_days")
        rule = "no old backup is removed, so its last good copies stay" if after == 0 else \
            f"no old backup is removed for {after} days, then they're cleaned up again (your choice for this job, ⚙️ Advanced)" if after > 0 else \
            "old backups are cleaned up all the same (your choice for this job, ⚙️ Advanced), so after a while none holds its files"
        empty_all = emptied_folders(kind, job)       # (every folder was empty: backed up, but nothing old is thinned)
        gone = list(dict.fromkeys([*skipped_folders(kind, job), *empty_all]))
        if not gone:
            self.set_status("No folder of this job is skipped now.")
            return

        def decide(path: str) -> None:
            def take_out() -> None:
                left = [s for s in job_sources(job) if s.rstrip("/") != path.rstrip("/")]
                if not left:
                    self._result("📂 Skipped folders", False, "It's this job's only folder — remove the job instead.")
                    return
                was = {k: copy.deepcopy(job.get(k)) for k in ("source", "sources")}
                job["sources"], job["source"] = left, left[0]
                ok, msg = self._regenerate_job(kind, job)
                if not ok:
                    job.update(was)
                    back, _m = self._regenerate_job(kind, job)      # (its script may be written already, without the folder)
                    self._result("📂 Skipped folders", False, f"It couldn't be taken out: {msg}\n\n" + (
                        "The job is as it was." if back else "⚠️ Check the job: open ✏️ Edit and save it once."))
                    return
                skipped_folder_done(kind, job, path)
                save_state(self.state)
                self.refresh_all()
                self._result("📂 Taken out", True, f"{path} isn't part of '{job['name']}' any more. Old backups are cleaned up "
                             "again as you set it, so the ones that still hold this folder go one by one: restore "
                             "what you need from them first (♻️ Get a File Back).")

            def meant() -> None:
                skipped_folder_done(kind, job, path, meant_empty=True)
                self._result("📂 Meant to be empty", True, f"{path} is backed up as it is from the next run on: empty. As soon "
                             "as it has files again, they're backed up too. Old backups are cleaned up again.")
            empty = os.path.isdir(path) and not os.path.islink(path)
            self._menu_fns(f"📂 {path}\n" + ("It held no files at the last run, like all of this job's folders. Until it has files "
                           f"again, {rule}{' (Prune Now waits too)' if after == 0 else ''}." if path in empty_all else
                           "It's there, but empty, or its .sync marker is missing." if empty else "It isn't "
                           "there: is its drive or share away?") + ("" if path in empty_all else " Its runs skip it, the job's other "
                           f"folders are backed up, and {rule}. It's picked up again "
                           "by itself as soon as it's back."), [
                               ("⏳ Leave it like this (nothing to do)", lambda: None),
                               *([("✅ It's meant to be empty", lambda: self._confirm(
                                   "Meant to be empty?", f"From the next run on {path} is backed up empty, and old backups are "
                                   "cleaned up again: after a while none holds its earlier files any more.", "Yes, it's empty "
                                   "on purpose", meant, "error"))] if empty else []),
                               ("➖ Take it out of this job…", lambda: self._confirm(
                                   "Take it out of this job?", f"{path} isn't backed up by '{job['name']}' any more, and old "
                                   "backups are cleaned up again: after a while none holds it any more. Files on this computer "
                                   "aren't touched.", "Take It Out", take_out, "error"))])
        if len(gone) == 1:
            decide(gone[0])
        else:
            self._menu_fns("📂 Which folder?", [(p, lambda p=p: decide(p)) for p in gone])

    def _open_destinations(self, kind: str, job: dict) -> None:
        def handle(v: dict | None) -> None:
            if not v:
                return
            if v["action"] == "add":
                self._add_destination(kind, job)
            elif v["action"] == "remove":
                extra = job.get("extra_repos", [])
                idx = v["index"] - 1
                if 0 <= idx < len(extra):
                    removed = extra.pop(idx)
                    pref = job.get("restore_pref")      # ("restore from" goes by number: 1 = the main one)
                    if isinstance(pref, int) and pref == idx + 2:
                        job.pop("restore_pref", None)
                        job.pop("restore_pref_always", None)
                    elif isinstance(pref, int) and pref > idx + 2:
                        job["restore_pref"] = pref - 1
                    if all(r.get("disabled") for r in restic_repos(job)):
                        job["disabled"] = False   # what's left must not be all switched off (nothing would run)
                    save_state(self.state)
                    ok, msg = self._regenerate_job(kind, job)
                    self.refresh_all()
                    self.set_status(f"Removed destination {removed['repo']} from '{job['name']}' (what's already "
                                    "stored there was left untouched)." if ok else f"⚠️ {msg}")
                self._open_destinations(kind, job)

        self.push_screen(ResticDestinationsModal(job, kind), handle)

    def _restic_add_destination(self, job: dict, prefill: dict | None = None, notice: str = "") -> None:
        self._add_destination("restic", job, prefill, notice)

    def _add_destination(self, kind: str, job: dict, prefill: dict | None = None, notice: str = "") -> None:
        pre = prefill or {}
        label = "Restic" if kind == "restic" else BACKUP_ENGINES[kind]["label"]
        has_pass = kind in ("restic", "borg", "kopia")
        taken = {r["repo"] for r in restic_repos(job)}
        found = [r["import"]["repo"] for r in getattr(self, "discovery_results", [])
                 if r.get("tool") == kind and r.get("import") and r["import"].get("repo")
                 and r["import"]["repo"] not in taken]
        placeholder = {"restic": "rclone:myremote:restic-repo", "borg": "ssh://user@host/~/borg-repo or /mnt/backup/borg",
                       "kopia": "rclone:myremote:kopia-repo or /mnt/backup/kopia",
                       "tar": "myremote:tar-backups or /mnt/usb/tar-backups"}[kind]
        what = "folder or remote" if kind == "tar" else "repository"
        fields: list[dict] = []
        if notice:
            fields.append({"kind": "note", "value": f"[bold red]⚠️ {notice}[/bold red]"})
        fields.append({"kind": "note", "value": f"Add another {label} {what} for [bold]{job['name']}[/bold] — "
                       f"{sources_display(job)} will be backed up there too, on the same schedule."})
        if found and not pre.get("repo"):
            fields.append({"kind": "select", "id": "found", "label": f"{label} backups found by 'Find Existing Backups':",
                           "options": [("— type a location below instead —", "")] + [(f, f) for f in found],
                           "value": ""})
        fields.append({"kind": "input", "id": "repo", "label": f"Location of the {what}:",
                       "value": pre.get("repo", ""), "placeholder": placeholder})
        fields.append(self._repo_pick_field(kind, job["name"]))
        if has_pass:
            fields += [
                {"kind": "input", "id": "rawpass", "label": "Its password (required for an existing repository; "
                 "blank = generate one for a new repository):", "value": "", "password": True},
                {"kind": "input", "id": "rawpass2", "label": PASSWORD_AGAIN_LABEL, "value": "", "password": True,
                 "placeholder": "Not needed for an existing repository"},
                {"kind": "input", "id": "passfile", "label": "…or an existing password file (optional):",
                 "value": pre.get("password_file", ""),
                 "placeholder": "blank = stored in ~/.config/backupmanager/restic-secrets/"},
                {"kind": "checkbox", "id": "import", "label": "Existing repository — use it as-is, never initialise it",
                 "value": pre.get("import_existing", True)},
            ]
        elif job.get("encrypt"):
            fields.append({"kind": "note", "value": "[dim]Archives are encrypted with this job's own passphrase, "
                                                    "the same for every destination.[/dim]"})

        def clean(v: dict) -> str:
            repo = (v.get("found") or v.get("repo") or "").strip()
            if kind == "kopia" and is_rclone_remote(repo):
                repo = f"rclone:{repo}"
            if not is_rclone_remote(repo) and not repo.startswith(("rclone:", "ssh://", "sftp:")):
                repo = os.path.expanduser(repo)
            return repo

        def validate(v: dict) -> str | None:
            repo = clean(v)
            if not repo:
                return f"Enter (or pick) a {what} location."
            if repo in taken or repo_key(repo) in {repo_key(x) for x in taken}:
                return "That's already one of this job's destinations."
            if dest_path_problem(repo):
                return dest_path_problem(repo)
            if kind == "kopia" and kopia_address_problem(repo):
                return kopia_address_problem(repo)
            if kind == "borg" and (is_rclone_remote(repo) or repo.startswith("rclone:")):
                return ("Borg can't use rclone remotes directly. Mount the remote under 'Rclone: Systemd Mounts' "
                        "and use the mount path, or use ssh://user@host/path.")
            if has_pass and not (kind == "borg" and v.get("import")):      # (an existing Borg one may really end with a space: its file keeps it)
                why = typed_password_problem(v.get("rawpass") or "", bool(v.get("import")))
                if why:
                    return why
            if has_pass:
                return password_again_problem(v.get("rawpass") or "", v.get("rawpass2") or "", bool(v.get("import")))
            return None

        def handle(v: dict | None) -> None:
            if not v:
                self._open_destinations(kind, job)
                return
            repo = clean(v)
            why = ssh_policy_problem([repo])
            if why:
                self._result("SSH key required", False, why)
                self._open_destinations(kind, job)
                return
            prefix = "" if kind == "restic" else f"{kind}-"
            secret_name = f"{prefix}{job['name']}--{slugify(repo, 'dest')}"
            # (never the file another of its places uses: two long addresses that start the same got one, and a password
            # typed for the second locked the job out of the first)
            used = {os.path.expanduser(r.get("password_file") or "") for r in restic_repos(job)}
            if str(RESTIC_SECRETS_DIR / f"{secret_name}.pass") in used:
                secret_name += "-" + hashlib.sha256(repo.encode()).hexdigest()[:12]

            def save(mark_import: bool, force_new: bool) -> None:
                imported = False if force_new else (mark_import or bool(v.get("import")))
                pass_path = ""
                if has_pass:
                    pass_path = self._job_password_file(kind, "", repo, secret_name, v.get("passfile", ""), v.get("rawpass", ""), not imported)
                    if not pass_path:
                        return
                job.setdefault("extra_repos", []).append(
                    {"repo": repo, "password_file": pass_path, "import_existing": imported})
                no_folder = kopia_make_local_folders(job, {repo})   # (made now, while you're here — never by a rewrite)
                save_state(self.state)
                ok, msg = self._regenerate_job(kind, job)
                self.refresh_all()
                self.update_dependency_indicator()
                state = ("existing repository" if imported else "new — created on the next run") if has_pass \
                    else "archives go there from the next run"
                self.set_status((f"✅ Added {repo} to '{job['name']}' ({state})." if ok else f"⚠️ {msg}")
                                + kopia_folder_note(no_folder))
                self._open_destinations(kind, job)

            if not has_pass:
                save(False, False)
                return
            password = self._probe_password(v.get("rawpass", ""), v.get("passfile", ""),
                                            str(RESTIC_SECRETS_DIR / f"{secret_name}.pass"))

            def reopen(msg: str) -> None:
                self._add_destination(kind, job, {"repo": repo, "password_file": v.get("passfile", ""),
                                                  "import_existing": bool(v.get("import"))}, msg)

            self._check_repo_then(kind, label, repo, password, False, bool(v.get("import")), save, reopen)

        self.push_screen(FormModal(f"🗂️ Add {label} Destination", fields, "Check & Add" if has_pass else "Add",
                                   "success", validate), handle)

