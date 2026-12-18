    # ----- 📍 choose where a backup goes (point and click) -----
    def _known_repos(self, kind: str) -> list[dict]:
        """Repositories this computer already backs up to: {repo, password_file, used_by}."""
        seen: dict[str, dict] = {}
        jobs = [("restic", j) for j in self.state.get("restic_jobs", [])] if kind == "restic" else \
            [(j.get("engine"), j) for j in self.state.get("backup_jobs", []) if j.get("engine") == kind]
        for _k, j in jobs:
            for r in restic_repos(j):
                seen.setdefault(r["repo"], {"repo": r["repo"], "password_file": r.get("password_file", ""),
                                            "used_by": j["name"]})
        if kind == "restic":
            for j in self.state.get("backrest_jobs", []):
                for d in br_dests(j):
                    seen.setdefault(d["uri"], {"repo": d["uri"], "password_file": "", "used_by": d.get("plan_id", "")})
        return list(seen.values())

    def _pick_backup_location(self, kind: str, name: str, done, exclude: set[str] | None = None) -> None:
        """A menu of places a backup can go: repositories already in use, a folder on this computer or a USB
        drive, a cloud remote, an SSH server. done(location, known) gets the choice (known = an existing
        repository's {repo, password_file} or None)."""
        slug = slugify(name or "backup", "backup")
        sub = {"restic": f"restic-{slug}", "borg": f"borg-{slug}", "kopia": f"kopia-{slug}"}.get(kind, f"tar-{slug}")
        items = []
        for r in self._known_repos(kind):
            if r["repo"] in (exclude or set()):
                continue
            # (shown without a login in the address: rest:https://user:pw@host/x is chosen as it is, but never shown)
            items.append((f"📋 {_strip_logins(r['repo'])}   (already used by {r['used_by']})", lambda r=r: done(r["repo"], r)))

        def local() -> None:
            start = next((d for d in (f"/media/{getpass_user()}", "/mnt", "/media") if os.path.isdir(d)), str(HOME))

            def chosen(path: str | None) -> None:
                if path:
                    done(self._repo_folder(path, sub), None)
            self.push_screen(FolderBrowserModal(LOCAL_SOURCE, "Local disk", start,
                                                title="📂 Choose a folder or drive to back up to",
                                                show_files=True), chosen)
        items.append(("💻 A folder on this computer, a second disk or a USB drive…", local))
        if kind in ("restic", "kopia", "tar") and shutil.which("rclone"):
            for rm in get_rclone_remotes_detailed():
                def cloud(rm=rm) -> None:
                    def chosen(path: str | None) -> None:
                        if path is None:
                            return
                        loc = source_location(rm["name"], remote_child(path, sub) if sub else path)
                        done(loc if kind == "tar" else f"rclone:{loc}", None)
                    self.push_screen(FolderBrowserModal(rm["name"], rm["name"], "",
                                                        title=f"☁️ Choose a folder on {rm['name']} — a "
                                                              f"'{sub}' folder is made inside it", show_files=True),
                                     chosen)
                items.append((f"☁️ {rm['name'].rstrip(':')}  ({rm['type']})…", cloud))
        if kind in ("restic", "borg"):
            for h in (getattr(self, "ssh_hosts_view", None) or [])[:20]:
                host, user = h.get("host") or h.get("name"), h.get("user") or getpass_user()
                if not host:
                    continue

                def ssh(host=host, user=user, port=h.get("port")) -> None:
                    def go(v: dict | None) -> None:
                        if v and v.get("path", "").strip():
                            done(ssh_repo_address(kind, user, host, port if str(port or "22") != "22" else "", v["path"]), None)
                    self.push_screen(FormModal(f"🖥 {user}@{host}", [
                        {"kind": "note", "value": "The folder on that server (it's made on the first backup). "
                                                  "Key login only — set it up on the SSH page first."},
                        {"kind": "input", "id": "path", "label": "Folder:", "value": f"/srv/backups/{sub}"}],
                        "Use It", "success"), go)
                items.append((f"🖥 SSH server {user}@{host}…", ssh))
        self._menu_fns(f"📍 Where should '{name or 'this job'}' be backed up to?", items)

    def _repo_pick_field(self, kind: str, name: str, field: str = "repo") -> dict:
        """A form row with 📍 Choose…: picks a location into the form's repository field (and, for a repository
        already in use, its password file and 'existing repository')."""
        def press(modal) -> None:
            vals = modal.collect()

            def picked(loc: str, known: dict | None) -> None:
                with contextlib.suppress(Exception):
                    modal.query_one(f"#f-{field}", Input).value = loc
                if known:
                    with contextlib.suppress(Exception):
                        if known.get("password_file"):
                            modal.query_one("#f-passfile", Input).value = known["password_file"]
                        modal.query_one("#f-import", Checkbox).value = True
            self._pick_backup_location(kind, vals.get("name") or name, picked, {str(vals.get(field) or "").strip()})
        return {"kind": "button", "id": f"{field}-pick", "label": "📍 Choose…", "on_press": press,
                "status": "[dim]a folder or USB drive, a cloud remote, an SSH server, or a repository you already "
                          "use — no typing needed[/dim]"}

    @staticmethod
    def _repo_folder(path: str, sub: str) -> str:
        """A picked local folder: an existing repository (or an empty folder) is used as it is; otherwise a
        folder for this job is made inside it, so a repository never lands among other files."""
        p = Path(path)
        try:
            is_repo = any((p / f).is_file() for f in ("kopia.repository.f", "kopia.repository")) if sub.startswith("kopia-") \
                else (p / "config").is_file() and (p / "data").is_dir()
            empty = p.is_dir() and not any(p.iterdir())
        except OSError:
            is_repo = empty = False
        return path if is_repo or empty else str(p / sub)

    # ----- 🧷 a job's .sync markers: check, make, re-establish -----
    def _job_markers(self, kind: str, job: dict, after_save: bool = False) -> None:
        """Show this job's .sync markers and offer to make / re-establish the ones that block it. after_save:
        only speak up when something's wrong (called right after a job is saved)."""
        if after_save:
            self._access_check(kind, job, after_save=True)   # (and what it can't read / write: said now, not at 3 am)
        locs = [loc for loc in job_marker_locations(kind, job)
                if loc and (shutil.which("rclone") or not is_rclone_remote(loc))]
        if not locs:
            if not after_save:
                self._result("🧷 .sync markers", True, "This job doesn't use .sync markers.")
            return
        if not after_save:
            self.set_status(f"🔍 Checking {len(locs)} .sync marker(s) of {job_title(kind, job)}…")

        def work_() -> None:
            checked = check_markers(locs, upgrade=True)
            items = marker_repair_items(self.state, locs, checked)
            self.call_from_thread(self._job_markers_show, kind, job, locs, checked, items, after_save)
        self.run_worker(work_, thread=True, group="job-markers", exclusive=True)

    def _job_markers_show(self, kind: str, job: dict, locs: list[str], checked: dict, items: list[dict],
                          after_save: bool) -> None:
        self.sync_marker_cache = {**getattr(self, "sync_marker_cache", {}),
                                  **{loc: st["state"] for loc, st in checked.items()}}
        if not items:
            if after_save:
                return
            lines = [f"{MARKER_ICONS.get(checked[loc]['state'], '?')} {MARKER_WORDS.get(checked[loc]['state'], '?'):<14}"
                     f" {loc}" for loc in locs]
            self._show_text(f"🧷 .sync markers — {job_title(kind, job)}",
                            "Every folder this job needs has its .sync marker:\n\n" + "\n".join(lines)
                            + ("\n\n⚠️ = couldn't be reached right now — check again when it's online."
                               if any(checked[loc]["state"] == "unknown" for loc in locs) else ""))
            return
        intro = (f"[bold yellow]⚠️ {job_title(kind, job)} was saved, but it won't run yet:[/bold yellow] "
                 "a folder it uses has no .sync marker." if after_save else
                 f"[bold]{job_title(kind, job)}[/bold] — the folders below block it.")

        def handle(chosen: list[tuple[str, bool]] | None) -> None:
            if chosen:
                self._reestablish_chosen(chosen)
            elif after_save:
                self.set_status("⚠️ Not done — the job won't run until its .sync markers are there "
                                "(Enter on the job › 🧷 .sync Markers).")
        self.push_screen(LostMarkersModal(items, intro=intro, title="🧷 .sync Markers"), handle)

    def _job_markers_selected(self, kind: str) -> None:
        if kind == "rsync":
            job = self._rs_selected()
        elif kind == "sync":
            job = self._selected_sync_job()
        elif kind == "restic":
            job = self._table_row("restic-table", self.state.get("restic_jobs", []))
        else:
            job = self._table_row(f"{kind}-table", self._engine_jobs(kind))
        if job:
            self._job_markers("sync" if kind == "rsync" else kind, job)

    def _access_check(self, kind: str, job: dict, after_save: bool = False) -> None:
        """🔍 What a job can and can't read (and, for a sync, write) — asked of the kernel as the job runs, each item
        explained (owner / group / everyone else) with its fix. after_save: only a short note when something's wrong."""
        targets = job_access_targets(kind, job)
        if not targets:
            if not after_save:
                self._result("🔍 Permissions check", True, "It runs as root, which reads every file here."
                             if job.get("trigger") == "cron-root" else "Nothing to check on this computer: its folders "
                             "are on other computers (their own tools check them).")
            return
        if not after_save:
            self.set_status(f"🔍 Checking what {job_title(kind, job)} can read…")

        def work_() -> None:
            res = access_scan(targets)
            text, n = access_report_text(kind, job, res)
            self.call_from_thread(done, text, n)

        def done(text: str, n: int) -> None:
            if after_save and n < 0:
                self.set_status(f"🔍 {job_title(kind, job)}: the permissions check couldn't run now — "
                                "Enter on the job › 🔍 to try again")
                return
            if after_save:
                if n:
                    self.notify(f"{n} item(s) it can't {'read or write' if kind == 'sync' else 'read'} — "
                                "Enter on the job › 🔍 permissions check shows which and why.",
                                title=f"⚠️ {job_title(kind, job)}", severity="warning", timeout=12)
                    self.set_status(f"⚠️ {job_title(kind, job)}: {n} item(s) it can't reach — 🔍 permissions check")
                return
            self.set_status("")
            self._show_text(f"🔍 {job_title(kind, job)} — permissions check", text)
        self.run_worker(work_, thread=True, group="access-check", exclusive=False)
