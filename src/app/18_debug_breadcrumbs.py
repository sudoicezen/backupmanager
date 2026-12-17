    # ----- 🐞 debug mode & report -----
    def _debug_menu(self) -> None:
        on = debug_on()

        def toggle() -> None:
            if on:
                DEBUG_FLAG.unlink(missing_ok=True)
            else:
                DEBUG_FLAG.parent.mkdir(parents=True, exist_ok=True)
                DEBUG_FLAG.write_text(time.strftime("%Y-%m-%d %H:%M"))
            log_activity("Debug", "Debug mode " + ("off" if on else "on"))
            self.set_status("🐞 Debug mode is " + ("off." if on else "on — commands the app runs are noted in "
                                                    f"{DEBUG_LOG}. Do what goes wrong, then 🐞 Make a Debug Report."))
        self._menu_fns("🐞 Debug" + (" — debug mode is ON" if on else ""), [
            ("📄 Make a debug report (personal details taken out)…", self._debug_report),
            (("⏹ Turn debug mode off" if on else "▶ Turn debug mode on — note every command the app runs"), toggle),
            ("🗑 Clear the debug log", lambda: (DEBUG_LOG.unlink(missing_ok=True), self.set_status("🐞 Cleared.")))])

    def _debug_report(self) -> None:
        fields = [
            {"kind": "note", "value": "Writes one text file with what's useful for finding a problem: versions, your "
                                      "jobs and their destinations, timers, the settings part of each job's script, "
                                      "the end of each job's last log, Setup Doctor, recent activity and the debug "
                                      "log. Your user name, home folder, host name, IP addresses, domains, bucket "
                                      "and remote names, e-mail addresses, webhooks and anything that looks like a "
                                      "password, token or key are replaced by placeholders (<ip-1>, <bucket-1>…). "
                                      "Password and key files are never read. You see it before you send it."},
            {"kind": "input", "id": "extra", "label": "Also hide these words (comma separated, e.g. a domain or a "
                                                      "server name):", "value": ""},
            {"kind": "checkbox", "id": "root", "value": True,
             "label": "Include migrated Backrest plans' scripts and logs (they belong to root — asks for sudo)"}]

        def go(v: dict | None) -> None:
            if not v:
                return
            root = bool(v["root"]) and bool(self.state.get("backrest_jobs")) and self._prime_sudo()
            extra = [w.strip() for w in v["extra"].split(",") if w.strip()]
            self.set_status("🐞 Writing the debug report…")

            def w() -> None:
                try:
                    txt = debug_report(self.state, extra, root)
                    f = Path.home() / f"backupmanager-debug-{time.strftime('%Y-%m-%d_%H%M')}.txt"
                    fd = os.open(f, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
                    with os.fdopen(fd, "w") as fh:
                        fh.write(txt)
                except Exception as e:  # noqa: BLE001 — a report problem (or a full disk) must never close the app
                    self.call_from_thread(self._result, "🐞 Debug report", False,
                                          f"The report couldn't be made or saved: {type(e).__name__}: {e}")
                    self.call_from_thread(self.set_status, "🐞 The debug report failed.")
                    return
                self.call_from_thread(self._show_text, f"🐞 {f} — read it before sharing", txt)
                self.call_from_thread(self.set_status, f"🐞 Saved: {f} (only you can read it). Look it over, then "
                                                       "send it.")
            self.run_worker(w, thread=True, group="debug")
        self.push_screen(FormModal("🐞 Debug report", fields, "Make it", "primary"), go)

    # ----- 🧭 breadcrumbs: find moved sources / destinations -----
    def _unlock_after_kill(self, repos: set[str]) -> None:
        """A killed restic leaves its lock behind: remove the stale ones for these repositories. Never Borg's: `borg
        break-lock` also breaks one another computer is using right now (two writers damage the repository), and borg
        itself clears a lock whose program on this computer is gone."""
        for kind, job in all_jobs(self.state):
            if kind in ("restic", "backrest") and job_repo_set(self.state, kind, job) & repos:
                try:
                    ctxs = [self._restic_ctx_for_br(job)] if kind == "backrest" else \
                        [self._restic_ctx_for_job(job, i) for i in range(1, len(restic_repos(job)) + 1)]
                    for c in ctxs:
                        if _norm_repo(c.get("repo_id") or c["repo"]) in repos:
                            _run_quiet(restic_ctx_cmd(c, "unlock"), timeout=120)
                except Exception:  # noqa: BLE001
                    continue

    def _crumb_find(self) -> None:
        self.set_status("🧭 Looking for breadcrumbs on every mounted disk (up to a minute and a half)…")
        self.notify("Looking on every mounted disk, pool and USB drive…", title="🧭 Breadcrumbs", timeout=6)
        self._crumb_worker()

    @work(thread=True, exclusive=True, group="crumbs")
    def _crumb_worker(self) -> None:
        probs = crumb_problems(self.state)
        found = crumb_scan() if probs else {}
        self.call_from_thread(self._crumb_show, probs, found)

    def _crumb_show(self, probs: list, found: dict) -> None:
        if not probs:
            self._result("🧭 Breadcrumbs", True, "Every source and local destination is where its jobs expect it "
                         "(or hasn't been given a breadcrumb yet).")
            return
        items, lost, other = [], [], []
        for c in probs:
            title = job_title(c["kind"], c["job"])
            if c["why"] == CRUMB_OTHER and c["path"] not in other:
                other.append(c["path"])
                items.append((f"🔁 {c['path']}: the drive or folder there now is a new one, on purpose…",
                              lambda c=c: self._crumb_other_drive(c["path"])))
            elif c["why"] != CRUMB_OTHER and c["role"] == "destination" and os.path.isdir(c["path"]) and c["path"] not in other:
                other.append(c["path"])
                items.append((f"✅ {c['path']}: that's the right drive or folder, put its breadcrumb back…", lambda c=c: self._crumb_put_back(c["path"])))
            cands = [f for f in found.get(c["id"], []) if os.path.normpath(f["path"]) != os.path.normpath(c["path"])]
            if not cands:
                lost.append(f"• {title}: {c['role']} {c['path']} — {c['why']}; not found on any mounted disk")
                continue
            for f in cands:
                fs = f["crumb"].get("fs") or {}
                what = fs.get("label") or fs.get("zfs_dataset") or fs.get("device") or ""
                items.append((f"📍 {title}: {c['role']} {c['path']}  →  now at {f['path']}" + (f"  ({what})" if what
                                                                                                else ""),
                              (lambda c=c, new=f["path"]: self._crumb_move(c["path"], new))))
        if lost:
            items.append(("❓ Not found: " + str(len(lost)) + " — plug the drive in / import the pool, then scan again",
                          lambda: self._show_text("🧭 Not found", "\n".join(lost))))
        items.append(("Close", lambda: None))
        self._menu_fns("🧭 Breadcrumbs: pick one to point its jobs at the new place", items)

    def _crumb_other_drive(self, path: str) -> None:
        asked = (crumb_read(path) or {}).get("id")

        def go() -> None:
            notes = []
            if not asked or (crumb_read(path) or {}).get("id") != asked:     # (the yes was for the drive that was there then)
                self._result("🧭 New drive", False, f"Nothing was changed: what's at {path} isn't what was there when you were asked. Scan again.")
                return
            for kind, job, was in crumb_accept(self.state, path):
                if kind == "sync":      # (its script doesn't check the note: only the Doctor does)
                    ensure_job_crumbs(kind, job)
                    ok, msg = True, ""
                else:
                    ok, msg = self._regenerate_job(kind, job)
                if not ok:      # (its script still knows the old one: the Doctor goes on saying so)
                    job["crumbs"] = was
                notes.append(("✅ " if ok else "❌ ") + job_title(kind, job) + ("" if ok else f": {msg} — open its ✏️ Edit and save it once"))
            save_state(self.state)
            log_activity("Breadcrumbs", f"{path}: another drive or folder, on purpose", "\n".join(notes))
            self.refresh_all()
            self._result("🧭 New drive", bool(notes) and not any(n.startswith("❌") for n in notes),
                         f"These jobs now use what's at {path}:\n\n" + "\n".join(notes) if notes else
                         f"Nothing was changed: no job knows {path} by another breadcrumb any more. Scan again.")
            self._doctor_run()
        self._confirm(f"Use what's at {path} from now on?",
                      "Its breadcrumb belongs to another drive or folder than the one your jobs know, so they skip it. Say yes "
                      "only if you changed it on purpose (a new drive, say). If the wrong drive is plugged in, plug in the right one "
                      "instead: nothing needs changing then.\n\nA folder that's backed up or synced also needs its new .sync marker "
                      "(Enter on the job › 🧷 .sync Markers).", "Use It", go, variant="warning")

    def _crumb_put_back(self, path: str) -> None:
        """A destination without its breadcrumb: the drive's bare folder, or the right place after a power cut or a new, empty drive. Only
        you can tell: nothing puts it back by itself."""
        holds = folder_holds(path)

        def go() -> None:
            notes = []
            for kind, job in all_jobs(self.state):
                mine = [c for c in job.get("crumbs") or [] if c.get("path") == path and c.get("id")] if kind in ("restic", "borg", "tar", "sync") else []
                if not mine:
                    continue
                for c in mine:
                    with contextlib.suppress(OSError):
                        (CRUMB_STATE_DIR / f"{c['id']}.seen").unlink(missing_ok=True)
                ensure_job_crumbs(kind, job)
                ok = (crumb_read(path) or {}).get("id") in [c["id"] for c in mine]
                notes.append(("✅ " if ok else "❌ ") + job_title(kind, job) + ("" if ok else ": couldn't write there (read-only, or full?)"))
                if not ok:      # (it stays refused: the folder may be the wrong one after all)
                    CRUMB_STATE_DIR.mkdir(parents=True, exist_ok=True)
                    for c in mine:
                        (CRUMB_STATE_DIR / f"{c['id']}.seen").touch()
            save_state(self.state)
            log_activity("Breadcrumbs", f"{path}: the right drive or folder, its breadcrumb put back", "\n".join(notes))
            self.refresh_all()
            self._result("🧭 Breadcrumb", bool(notes) and not any(n.startswith("❌") for n in notes), f"{path}:\n\n" + "\n".join(notes) +
                         "\n\nBackups go there again from the next run. A new, empty drive: a restic or Borg job says at that run how to let it "
                         "begin there.")
            self._doctor_run()
        self._confirm("Is that the right drive?",
                      f"{path} had a breadcrumb that tells your jobs it's the right place, and now it has none. There now: {holds}.\n\n"
                      "Say yes when the right drive is plugged in (a power cut can take the breadcrumb along), or when it's a new, empty "
                      "one on purpose. If the drive isn't plugged in, this is only its empty folder on this computer's own disk: your "
                      "backups would go there.", "It's the Right One", go, variant="warning")

    def _crumb_move(self, old: str, new: str) -> None:
        def go() -> None:
            notes = move_path_everywhere(self.state, old, new, self._prime_sudo())
            save_state(self.state)
            log_activity("Breadcrumbs", f"{old} → {new} (found by its breadcrumb)", "\n".join(notes))
            self.refresh_all()
            self._result("🧭 Updated", not any(n.startswith("❌") for n in notes), f"Every job now uses {new} instead of {old}:\n\n" +
                         ("\n".join(notes) or "(nothing referred to the old place)"))
            self._doctor_run()
        self._confirm(f"Point everything at {new}?",
                      f"Jobs, mounts and syncs using {old} are changed to {new}, and their scripts rewritten. The "
                      "same breadcrumb is there - but a copy of the folder has it too, so check that this is the "
                      "place you use now.", "📍 Update", go, variant="primary")

