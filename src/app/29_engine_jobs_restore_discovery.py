    # --- Borg / Kopia / Tar jobs ---
    def _engine_jobs(self, engine: str) -> list[dict]:
        return [j for j in self.state.get("backup_jobs", []) if j.get("engine") == engine]

    def refresh_engine_tables(self) -> None:
        states = unit_states([f"{backup_unit_base(e, j['name'])}.{x}" for e in BACKUP_ENGINES for j in self._engine_jobs(e)
                              for x in ("timer", "service")])
        for engine, eng in BACKUP_ENGINES.items():
            t = self.query_one(f"#{engine}-table", DataTable)
            t.clear()
            for j in self._engine_jobs(engine):
                tstat = get_unit_timer_status(backup_unit_base(engine, j["name"]), states)
                if eng["dwm"]:
                    ret = f"{j.get('keep_daily', 7)}d / {j.get('keep_weekly', 4)}w / {j.get('keep_monthly', 6)}m" + (
                        f" / {j['keep_yearly']}y" if j.get("keep_yearly") else "")
                else:
                    ret = f"last {j.get('keep_last', 5)}"
                    if engine == "tar":
                        ret += f" · {j.get('compression', 'zstd')}{' · gpg' if j.get('encrypt') else ''}"
                n_repos = len(restic_repos(j))
                t.add_row(j["name"], sources_display(j),
                          j["repo"] + (f"  (+{n_repos - 1} more)" if n_repos > 1 else ""),
                          j.get("schedule", "manual"), ret,
                          timer_status_label(tstat, j.get("schedule", "manual")),
                          *getattr(self, "_engine_health_cache", {}).get(f"{engine}:{j['name']}", ("…", "…")))
        self._engine_health_at = 0.0

    def _adv_field(self, kind: str, adv: dict) -> dict:
        """A form row: ⚙️ Advanced… and whether anything there isn't as recommended. The choices are kept in `adv` until Save."""
        def press(modal) -> None:
            def chosen(v: dict | None) -> None:
                if v is not None:
                    adv.update(adv_from(v))
                    modal.set_status("advanced", adv_summary(adv, kind, {}))
            self.push_screen(FormModal("⚙️ Advanced", adv_fields(adv, kind, {}), "Use These", "primary", adv_problem), chosen)
        return {"kind": "button", "id": "advanced", "label": "⚙️ Advanced…", "status": adv_summary(adv, kind, {}), "on_press": press}

    def _backup_job_fields(self, engine: str, j: dict, editing: bool) -> list[dict]:
        eng = BACKUP_ENGINES[engine]
        cur_sched = j.get("schedule", "*-*-* 02:00:00")
        preset_values = {v for _, v in SCHEDULE_PRESETS if v != "CUSTOM"}
        fields: list[dict] = [
            {"kind": "note", "value": f"[dim]{eng['blurb']}[/dim]"},
            {"kind": "input", "id": "name", "label": "Job Slug (letters, digits, - _ .):",
             "value": j.get("name", ""), "placeholder": "documents", "disabled": editing},
            {"kind": "paths", "id": "source", "label": "Folders to back up (one per line — all go into the same backup):",
             "value": job_sources(j)},
            {"kind": "input", "id": "repo", "label": eng["repo_label"],
             "value": j.get("repo", ""), "placeholder": eng["repo_placeholder"]},
            self._repo_pick_field(engine, j.get("name", "")),
            {"kind": "select", "id": "sched-preset", "label": "Schedule Preset:", "options": SCHEDULE_PRESETS,
             "value": cur_sched if cur_sched in preset_values else "CUSTOM"},
            {"kind": "input", "id": "sched-custom", "label": "Systemd OnCalendar Expression (or 'manual'):",
             "value": cur_sched},
        ]
        if eng["dwm"]:
            fields += [
                {"kind": "input", "id": "keep_daily", "label": "Keep Daily:", "value": j.get("keep_daily", 7)},
                {"kind": "input", "id": "keep_weekly", "label": "Keep Weekly:", "value": j.get("keep_weekly", 4)},
                {"kind": "input", "id": "keep_monthly", "label": "Keep Monthly:", "value": j.get("keep_monthly", 6)},
                {"kind": "input", "id": "keep_yearly", "label": "Keep Yearly (0 = none):",
                 "value": j.get("keep_yearly", 0) or 0},
            ]
        else:
            fields.append({"kind": "input", "id": "keep_last", "label": "Keep the newest N archives:",
                           "value": j.get("keep_last", 5)})
        if engine == "tar":
            fields += [
                {"kind": "select", "id": "compression", "label": "Compression:",
                 "options": [("zstd (fast, good ratio)", "zstd"), ("gzip (most compatible)", "gzip"),
                             ("xz (smallest, slow)", "xz"), ("none", "none")],
                 "value": j.get("compression", "zstd")},
                {"kind": "checkbox", "id": "encrypt",
                 "label": "Encrypt archives with GPG (AES-256, uses the password below)",
                 "value": j.get("encrypt", False)},
                {"kind": "checkbox", "id": "keep_extra", "value": bool(j.get("keep_extra", not editing and not j)),
                 "label": "Keep ACLs and extended attributes, and store sparse files small (tar --acls --xattrs --sparse)"},
                {"kind": "note", "value": "[dim]Hard links are always kept. Only folders on a Linux disk have these; unpacking needs GNU tar, "
                                          "which every Linux system has.[/dim]"},
            ]
        fields += [
            {"kind": "textarea", "id": "excludes",
             "label": "Leave out (one per line — a name, a path or a pattern, e.g. *.tmp, node_modules):",
             "value": "\n".join(excl_list(j.get("excludes", "*.tmp,*.part,*~")))},
            {"kind": "input", "id": "passfile",
             "label": "Password File (blank = auto-generate under ~/.config/backupmanager/restic-secrets/):",
             "value": j.get("password_file", ""), "placeholder": "Auto-managed keyfile"},
            {"kind": "input", "id": "rawpass",
             "label": "Repository Password (needed for an existing repository; blank = keep current, "
                      "or generate one for a brand-new repository):",
             "value": "", "password": True, "placeholder": "Leave blank to keep existing / auto-generate"},
            {"kind": "input", "id": "rawpass2", "label": PASSWORD_AGAIN_LABEL, "value": "", "password": True,
             "placeholder": "Not needed for an existing repository"},
            {"kind": "note", "value": "[dim]Tick the next box for a repository that already exists: it is never "
                                      "re-initialised, and its existing password is required.[/dim]"},
            {"kind": "checkbox", "id": "import",
             "label": "Existing repository — import it",
             "value": j.get("import_existing", False)},
            {"kind": "checkbox", "id": "marker", "label": "Ensure a .sync safety marker exists in every source folder",
             "value": True},
        ]
        if engine == "borg":
            fields.append({"kind": "checkbox", "id": "auto_unlock", "value": bool((j.get("limits") or {}).get("auto_unlock")),
                           "label": "🔓 Always break a leftover lock before each backup, prune and check (only when "
                                    "no other borg runs on this computer)"})
        return fields

    def _open_backup_job_modal(self, engine: str, existing: dict | None = None, prefill: dict | None = None,
                               notice: str = "") -> None:
        eng = BACKUP_ENGINES[engine]
        editing = existing is not None
        base = prefill or existing or {}

        def validate(v: dict) -> str | None:
            name = sanitize_slug(v.get("name") or base.get("name", ""))
            if not name or not v.get("repo"):
                return "Slug and repository/destination are required."
            problem = sources_problem(v.get("source") or []) or \
                (dest_path_problem(v["repo"]) if v["repo"].strip() != (existing or {}).get("repo") else None)
            problem = problem or (kopia_address_problem(v["repo"]) if engine == "kopia" else None)
            if engine == "tar" and any(not s.rstrip("/") for s in v.get("source") or []):
                problem = "A tar job can't back up / itself — choose the folders in it (/etc, /home…), or use Restic or Borg for the whole system."
            if problem:
                return problem
            if not editing and any(j["name"] == name for j in self._engine_jobs(engine)):
                return f"A {eng['label']} job named '{name}' already exists."
            if not editing and any(name in job_tags(j) for _k, j in all_jobs(self.state)):
                return name_taken_note(self.state, name)   # (a renamed job's backups are still filed under it)
            try:
                for k in ("keep_daily", "keep_weekly", "keep_monthly", "keep_yearly", "keep_last"):
                    if k in v and int(v[k]) < 0:
                        return "Retention values can't be negative."
                    if k in v and int(v[k]) > 100000:
                        return "Retention values: 100000 at most."
                # (borg needs at least one to keep: all 0 made its prune fail — and so the job — at every run)
                if engine == "tar" and int(v.get("keep_last") or 0) < 1:
                    return "Keep at least one archive."
                if engine in ("borg", "kopia") and all(int(v.get(k) or 0) == 0 for k in
                                             ("keep_daily", "keep_weekly", "keep_monthly", "keep_yearly")):
                    return "Keep at least one backup (daily, weekly, monthly or yearly) — that's the rule for which ones stay."
            except ValueError:
                return "Retention values must be whole numbers."
            why = oncalendar_problem(v.get("sched-custom") or "")
            if why:
                return why
            if engine == "borg" and (is_rclone_remote(v["repo"]) or v["repo"].startswith("rclone:")):
                return ("Borg can't use rclone remotes directly. Mount the remote under 'Rclone: Systemd Mounts' "
                        "and use the mount path, or use ssh://user@host/path.")
            # (a name with a line break can't be a line of the job's list files; one that isn't UTF-8 stops Borg at every run)
            why = borg_names_problem(v.get("source") or [], v.get("excludes") or "", [v["repo"]], [v.get("passfile") or ""]) \
                if engine == "borg" else ""
            if why:
                return why
            needs_pass = eng["password"] or (engine == "tar" and v.get("encrypt"))
            # (a new one's only: an existing Borg or tar backup may really have such a password, and its file keeps the space)
            why = typed_password_problem(v.get("rawpass") or "") if needs_pass and not editing and not v.get("import") else None
            if needs_pass:
                why = why or password_again_problem(v.get("rawpass") or "", v.get("rawpass2") or "", bool(v.get("import")))
            if why:
                return why
            if needs_pass and v.get("import") and not v.get("rawpass"):
                pf = v.get("passfile") or ""
                if pf and path_look(pf) == "?":
                    return cant_look_text(pf) + "."
                if not pf or not path_look(pf):
                    return "Importing an existing repository needs its password (or an existing password file)."
            return None

        draft = {"pre_steps": [dict(x) for x in base.get("pre_steps") or []], "pre_strict": bool(base.get("pre_strict"))}

        adv = {k: base[k] for k in adv_keys(base, engine) if k in base}

        def handle(v: dict | None) -> None:
            if v:
                v.update(pre_steps=draft["pre_steps"], pre_strict=draft["pre_strict"], adv=adv)
                self._save_backup_entry(engine, v, existing)

        title = f"🛡️ Edit {eng['label']} Job: {existing['name']}" if editing else (
            f"📥 Import Existing {eng['label']} Backup" if prefill else f"🛡️ New {eng['label']} Backup Job")
        fields = self._backup_job_fields(engine, base, editing)
        if notice:
            fields.insert(0, {"kind": "note", "value": f"[bold red]⚠️ {notice}[/bold red]"})
        fields.append(self._presteps_field(engine, draft, lambda m: {
            "name": sanitize_slug(m.collect().get("name") or base.get("name", "")) or "new-job",
            "sources": list(m.collect().get("source") or [])}))
        fields.append(self._adv_field(engine, adv))
        self.push_screen(FormModal(title, fields, "Save Job", "success", validate), handle)

    def _commit_backup_entry(self, engine: str, v: dict, existing: dict | None) -> None:
        eng = BACKUP_ENGINES[engine]
        if existing and not any(j is existing or (j.get("engine") == engine and j.get("name") == existing.get("name"))
                                for j in self.state.get("backup_jobs", [])):
            # (r2-app-b-7: removed while its repository was being checked — up to 90 s on a slow remote: the save never brings it back)
            self._result("Not saved", False, f"'{existing.get('name')}' was removed while its repository was being checked, so this edit "
                         "wasn't saved. Its backups and password file are still there: make the job again to use them.")
            return
        name = sanitize_slug(v.get("name") or (existing or {}).get("name", ""))
        if not existing and len(name) > 100:   # (its script, unit and log names add ~40: too long crashed the save)
            self._result("Job name", False, "That name is too long — 100 characters at most.")
            return
        sources = list(v["source"])
        source = sources[0]
        repo = v["repo"].strip()
        if engine == "kopia" and is_rclone_remote(repo):
            repo = f"rclone:{repo}"
        if not is_rclone_remote(repo) and not repo.startswith(("rclone:", "ssh://")):
            repo = os.path.expanduser(repo)

        self._prepare_backup_sources(sources, bool(v.get("marker")))

        needs_pass = eng["password"] or (engine == "tar" and v.get("encrypt"))
        pass_file = ""
        was = next((j for j in self.state.get("backup_jobs", []) if j.get("engine") == engine and j["name"] == name), None)
        if needs_pass and was and not v.get("passfile") and not v.get("rawpass") and was.get("password_file") and \
                repo_key(was.get("repo", "")) == repo_key(repo):
            pass_file = was["password_file"]
        elif needs_pass:
            pass_file = self._job_password_file(engine, name, repo, free_secret_slug(self.state, f"{engine}-{name}", engine, name),
                                                v.get("passfile", ""), v.get("rawpass", ""), not v.get("import"))
            if not pass_file:
                return
        job = {
            "created": int(time.time()),     # ("just created", not "overdue"; an edit keeps the first one)
            "engine": engine,
            "name": name,
            "source": source,
            "sources": sources,
            "repo": repo,
            "schedule": v.get("sched-custom") or "manual",
            "excludes": excl_text(str(v.get("excludes", "")).splitlines()),
            "password_file": pass_file,
            "import_existing": bool(v.get("import")),
            "timer_enabled": True,
            **(v.get("adv") or {}),
        }
        if eng["dwm"]:
            job.update({k: int(v.get(k) or 0) for k in ("keep_daily", "keep_weekly", "keep_monthly", "keep_yearly")})
        else:
            job["keep_last"] = int(v["keep_last"])
        if engine == "tar":
            job["compression"] = v.get("compression", "zstd")
            job["keep_extra"] = bool(v.get("keep_extra")) and all(keeps_extra([x]) for x in job_sources(job))   # (never asked of a share or a FAT stick)
            job["encrypt"] = bool(v.get("encrypt"))

        jobs = self.state.setdefault("backup_jobs", [])
        previous = next((j for j in jobs if j.get("engine") == engine and j["name"] == name), None)
        if previous is None:
            forget_job_notes(backup_logs_dir(engine), name)
        if previous:
            # Editing keeps everything the editor doesn't show (limits & always unlock, alert channel, tag,
            # checks, drills, crumbs…) and the timer as it was; only what the editor shows changes.
            kept = json.loads(json.dumps(previous))
            if not eng["dwm"]:
                for k in ("keep_daily", "keep_weekly", "keep_monthly", "keep_yearly"):
                    kept.pop(k, None)
            job = {**kept, **job, "timer_enabled": previous.get("timer_enabled", True)}
            if previous.get("created"):
                job["created"] = previous["created"]
            else:
                job.pop("created", None)
            if not job.get("password_file") and previous.get("password_file"):
                # encryption switched off: older archives are still encrypted and need this key to restore
                job["password_file"] = previous["password_file"]
        if "auto_unlock" in v and engine == "borg":
            lim = job.setdefault("limits", {})
            if bool(lim.get("auto_unlock")) != bool(v["auto_unlock"]):
                lim["auto_unlock"] = bool(v["auto_unlock"])
                install_limits(engine, job)
        if previous and previous.get("extra_repos"):
            # Editing must keep the job's extra destinations (managed under 🗂️ Destinations).
            job["extra_repos"] = [r for r in previous["extra_repos"] if r.get("repo") != repo]
        self.state["backup_jobs"] = list(jobs)
        put_in_place(self.state["backup_jobs"], job, lambda j: j.get("engine") == engine and j["name"] == name)
        # (a new local kopia folder: made now, while you're here — only for destinations new in this save, or one that
        # couldn't be made the last time)
        if previous and previous.get("kopia_folders_todo"):
            job["kopia_folders_todo"] = list(previous["kopia_folders_todo"])
        no_folder = kopia_make_local_folders(job, {r["repo"] for r in restic_repos(job)} -
                                             {r["repo"] for r in (restic_repos(previous) if previous else [])})
        save_state(self.state)
        ok, msg = generate_engine_backup_files(job, self.state)
        self.refresh_all()
        if self.selected_log_unit == "ALL" and self.log_streaming:
            self.restart_log_stream()
        extra = f" (Keyfile: {pass_file})" if pass_file and not v.get("import") else ""
        self.set_status((f"✅ {msg}{extra}" if ok else f"⚠️ {msg}") + kopia_folder_note(no_folder))
        # Make sure any tool this particular job needs (rclone, gpg, zstd, ssh...) is present.
        self.update_dependency_indicator()
        self._job_markers(engine, job, after_save=True)

    def _handle_engine_button(self, bid: str) -> bool:
        m = re.match(r"^btn-(borg|kopia|tar)-(add|edit|run|list|restore|prune|timer|del|dests|find|progress|presteps|check|limits|drill|unlock|markers)$", bid)
        if not m:
            return False
        engine, action = m.groups()
        if action == "run":
            self._engine_pick_jobs_to_run(engine)
            return True
        if action == "progress":
            self._engine_show_progress(engine)
            return True
        if action == "add":
            self._open_backup_job_modal(engine)
            return True
        if action == "find":
            self._open_repo_finder(engine)
            return True
        job = self._table_row(f"{engine}-table", self._engine_jobs(engine))
        if not job:
            return True
        if action == "presteps":
            self._presteps_dialog(engine, job)
            return True
        if action == "markers":
            self._job_markers(engine, job)
            return True
        if action == "check":
            self._check_dialog(engine, job)
            return True
        if action == "limits":
            self._limits_dialog(engine, job)
            return True
        if action == "drill":
            self._drill_dialog(engine, job)
            return True
        if action == "unlock":
            self._unlock_dialog(engine, job)
            return True
        if action == "edit":
            self._open_backup_job_modal(engine, existing=job)
        elif action == "dests":
            self._open_destinations(engine, job)
        elif action in ("list", "restore"):
            self._pick_restic_repo(job, "Browse backups in which destination?",
                                   lambda idx: self.push_screen(SnapshotBrowserModal(self._engine_ctx(engine, job, idx))))
        elif action == "prune":
            self._confirm(f"Prune '{job['name']}' now?", "Deletes the old backups the retention settings no longer "
                          "keep — they can't be restored afterwards.", "Prune",
                          lambda: self.run_engine_script_worker(engine, job, "prune"))
        elif action == "run":
            self.run_engine_script_worker(engine, job, action)
        elif action == "timer":
            tstat = get_unit_timer_status(backup_unit_base(engine, job["name"]))
            if tstat["timer_active"] == "active":
                run_systemctl_user("disable", "--now", tstat["timer_name"])
                job["timer_enabled"] = False
                save_state(self.state)
                self.refresh_engine_tables()
                self.set_status(f"⏸ Disabled timer {tstat['timer_name']}.")
            else:
                if job.get("schedule", "manual").lower() == "manual":
                    job["schedule"] = "*-*-* 02:00:00"
                job["timer_enabled"] = True
                save_state(self.state)
                ok, msg = generate_engine_backup_files(job, self.state)
                self.refresh_engine_tables()
                self.set_status(f"✅ {msg}" if ok else f"⚠️ {msg}")
        elif action == "del":
            def do_remove() -> None:
                remove_backup_job_files(engine, job["name"], job)
                # (by engine and name: a save that ended while this question was open put a new copy of the job in its place)
                self.state["backup_jobs"] = [j for j in self.state.get("backup_jobs", []) if j is not job and not (
                    j.get("engine") == engine and j.get("name") == job["name"])]
                save_state(self.state)
                self.refresh_all()
                self.set_status(f"Removed {engine} job '{job['name']}' (repository data & password file kept).")

            self._confirm(f"Remove {BACKUP_ENGINES[engine]['label']} job '{job['name']}'?",
                          "The script, service and timer are removed. Your backups and password file are kept.",
                          "Remove Job", do_remove, footer=AGREE_RESTORABLE)
        return True

    @work
    async def run_engine_script_worker(self, engine: str, job: dict, action: str, repo_index: int = 1) -> None:
        script = backup_script_path(engine, job["name"])
        if not script.exists():
            generate_engine_backup_files(job, self.state)
        args = {"run": [], "list": ["--list"], "prune": ["--prune-only"]}[action]
        label = {"run": "backup", "list": "listing", "prune": "prune"}[action]
        self.set_status(f"⏳ Running {engine} {label} for '{job['name']}'...")
        if action == "run":
            rc, out = await self._run_backup_with_progress(
                f"💾 {BACKUP_ENGINES[engine]['label']} backup — {job['name']}", [str(script)],
                {**os.environ, "REPO_INDEX": str(repo_index), "BM_MANUAL": "1"}, backup_logs_dir(engine), job["name"],
                restic=False)
            self.refresh_engine_tables()
            if self._left_alone(out, job["name"]):
                return
            self.set_status(f"✅ {engine} backup completed for '{job['name']}'." if rc == 0 else
                            f"❌ {engine} backup failed for '{job['name']}' (exit {rc}) — see the progress window.")
            return
        try:
            proc = await asyncio.create_subprocess_exec(
                str(script), *args, stdin=asyncio.subprocess.DEVNULL, stdout=asyncio.subprocess.PIPE, stderr=asyncio.subprocess.STDOUT,
                env={**os.environ, "REPO_INDEX": str(repo_index), "BM_UNLOCK": "1"},  # prune: stale locks only
            )
            stdout, _ = await proc.communicate()
        except Exception as e:
            self.set_status(f"❌ Could not run {script.name}: {e}")
            return
        output = stdout.decode("utf-8", errors="replace").strip()
        self.refresh_engine_tables()
        if action == "list":
            text = format_kopia_listing(output)[0] if engine == "kopia" and proc.returncode == 0 else output
            self.push_screen(ResticSnapshotsModal(
                f"{BACKUP_ENGINES[engine]['label']} — {job['name']}", text or "Nothing found."))
            self.set_status(f"Loaded {engine} listing for '{job['name']}'.")
        elif proc.returncode == 0:
            self.set_status(f"✅ {engine} {label} completed for '{job['name']}'.")
        else:
            last = output.splitlines()[-1] if output else f"exit code {proc.returncode}"
            self.set_status(f"❌ {engine} {label} failed for '{job['name']}': {last}")

    # --- Restore (Restic / Borg / Kopia / Tar) ---
    def _restic_restore_selected(self) -> None:
        jobs = self.state.get("restic_jobs", [])
        job = self._table_row("restic-table", jobs)
        if job:
            self._pick_restic_repo(job, "Restore from which repository?",
                                   lambda idx: self.restore_flow_worker("restic", job, idx))

    def _restic_browse_selected(self) -> None:
        job = self._table_row("restic-table", self.state.get("restic_jobs", []))
        if job:
            self._pick_restic_repo(job, "Restore from which repository?",
                                   lambda idx: self._open_snapshot_browser(self._restic_ctx_for_job(job, idx)))

    def _pick_restic_repo(self, job: dict, title: str, then) -> None:
        """Jobs with several destinations: restore from the preferred one (if it's set to 'always' and can be
        reached), otherwise ask — preferred and reachable ones first, each labelled (USB drive, cloud…)."""
        repos = restic_repos(job)
        if len(repos) == 1:
            then(1)
            return
        info = [(i + 1, r["repo"], *dest_kind_label(r["repo"])) for i, r in enumerate(repos)]
        pref = job.get("restore_pref")
        pref = pref if isinstance(pref, int) and 1 <= pref <= len(repos) else None
        if pref and job.get("restore_pref_always"):
            if info[pref - 1][3]:
                self.set_status(f"Using your preferred destination {_no_login(info[pref - 1][1])} (change: the "
                                "destination list in this window, or Destinations…).")
                then(pref)
                return
            self.notify(f"Your preferred destination {_no_login(info[pref - 1][1])} isn't connected — pick another.",
                        title="Restore from", timeout=8)
        order = sorted(info, key=lambda x: (x[0] != pref, not x[3], x[0]))
        default = next((x[0] for x in order if x[3]), order[0][0])
        opts = [(f"{'★ ' if n == pref else ''}{n}. {_no_login(repo)}   —   {label}", str(n)) for n, repo, label, _ok in order]
        fields = [
            {"kind": "select", "id": "idx", "label": "Restore from:", "options": opts, "value": str(default)},
            {"kind": "select", "id": "remember", "label": "Next time:", "value": "always" if job.get(
                "restore_pref_always") else ("pref" if pref else "ask"),
             "options": [("Ask me each time (this one is ticked first)", "pref"),
                         ("Always use this one, without asking (asks only if it can't be reached)", "always"),
                         ("Ask each time, no preference", "ask")]},
            {"kind": "note", "value": "[dim]A USB drive or local disk is usually much faster to restore from than "
                                      "the cloud; the cloud is there for when the drive is lost too.[/dim]"},
        ]

        def go(v: dict | None) -> None:
            if not v:
                return
            n = int(v["idx"])
            if v["remember"] == "ask":
                job.pop("restore_pref", None)
                job.pop("restore_pref_always", None)
            else:
                job["restore_pref"] = n
                job["restore_pref_always"] = v["remember"] == "always"
            save_state(self.state)
            then(n)
        self.push_screen(FormModal(title, fields, "Continue", "primary"), go)

    @work
    async def restore_flow_worker(self, kind: str, job: dict, repo_index: int = 1) -> None:
        if kind == "restic":
            script = SCRIPTS_DIR / f"restic-backup-{job['name']}.sh"
            if not script.exists():
                generate_restic_backup_files(job, self.state)
            list_args = ["--snapshots"]
            id_label = "Snapshot ID to restore (or 'latest'):"
        else:
            script = backup_script_path(kind, job["name"])
            if not script.exists():
                generate_engine_backup_files(job, self.state)
            list_args = ["--list"]
            id_label = BACKUP_ENGINES[kind]["id_label"]
        self.set_status(f"⏳ Loading restore points for '{job['name']}'...")
        try:
            proc = await asyncio.create_subprocess_exec(
                str(script), *list_args, stdin=asyncio.subprocess.DEVNULL, stdout=asyncio.subprocess.PIPE, stderr=asyncio.subprocess.STDOUT,
                env={**os.environ, "REPO_INDEX": str(repo_index), "BM_UNLOCK": "1"},  # prune: stale locks only
            )
            stdout, _ = await proc.communicate()
        except Exception as e:
            self.set_status(f"❌ Could not run {script.name}: {e}")
            return
        out = stdout.decode("utf-8", errors="replace").strip()
        if proc.returncode != 0:
            self.set_status(f"❌ Couldn't list restore points: {out.splitlines()[-1] if out else proc.returncode}")
            return
        listing, default_id = format_restore_listing(kind, out, job, repo_index)
        live = [Path(x).resolve() for x in job_sources(job)]

        def validate(v: dict) -> str | None:
            if not v.get("rid") or not v.get("target"):
                return "Choose a restore point and a target directory."
            target = Path(os.path.expanduser(v["target"])).resolve()
            for source in live:
                if target == source or source in target.parents or target in source.parents:
                    return (f"Restore into a separate folder — not a live source ({source}), inside it, "
                            "or above it.")
            look = path_look(target)
            if look == "?":
                return cant_look_text(target) + " — pick another folder."
            if look == "file":   # (a file: never a crash — and never restored over)
                return f"{target} is a file, not a folder — pick a new folder."
            try:
                if look and any(target.iterdir()):
                    return "Target folder isn't empty — pick a new folder."
            except OSError as e:
                return f"Can't look inside {target} ({e.strerror or e}) — pick another folder."
            return None

        def handle(v: dict | None) -> None:
            if v:
                self._run_restore_in_terminal(script, v["rid"], os.path.expanduser(v["target"]), repo_index)

        self.push_screen(FormModal(
            f"♻️ Restore — {job['name']} ({kind})",
            [
                {"kind": "text", "value": listing},
                {"kind": "input", "id": "rid", "label": id_label, "value": default_id},
                {"kind": "input", "browse": "folder", "id": "target", "label": "Restore into (new, empty folder):",
                 "value": str(HOME / "restore" / f"{kind}-{job['name']}")},
            ],
            "Restore", "warning", validate, agree=True), handle)
        self.set_status("Pick a restore point.")

    def _run_restore_in_terminal(self, script: Path, rid: str, target: str, repo_index: int = 1) -> None:
        with self.suspend():
            print(f"\n>>> Restoring '{rid}' into {target}\n")
            res = subprocess.run([str(script), "--restore", rid, target],
                                 env={**os.environ, "REPO_INDEX": str(repo_index)})
            print("\n✅ Restore finished." if res.returncode == 0 else f"\n❌ Restore exited with code {res.returncode}.")
            press_enter()
        self.set_status(f"✅ Restored into {target}" if res.returncode == 0 else f"❌ Restore failed ({res.returncode}).")

    # --- Discovery of existing backups ---
    def _refresh_discovery_remotes(self) -> None:
        sel = self.query_one("#disc-remote", Select)
        opts = [("💻 Local disk (this computer)", LOCAL_SOURCE)] + [
            (f"☁️ {r['name']} ({r['type']})", r["name"]) for r in self.remotes_list
        ]
        def fill() -> None:
            with self.prevent(Select.Changed):
                cur = sel.value
                sel.set_options(opts)
                pick, self._disc_pick = getattr(self, "_disc_pick", ""), ""     # (a remote chosen on another page)
                for want in (pick, "" if sel_empty(cur) else cur):
                    if want and want in [v for _, v in opts]:
                        sel.value = want
                        break
            if pick and sel.value == pick:
                self._on_discovery_source_changed(pick)
            self._update_discovery_target()
        self._when_mounted(sel, fill)      # (the Find Backups page may not be built yet)

    def _discovery_source(self) -> str:
        val = self.query_one("#disc-remote", Select).value
        return "" if sel_empty(val) else str(val)

    def _update_discovery_target(self) -> None:
        """Show the exact location that 'Scan' will use, next to the buttons."""
        src = self._discovery_source()
        label = self.query_one("#disc-target", Label)
        if not src:
            label.update("[dim]Choose a source to scan[/dim]")
            return
        loc = source_location(src, self.query_one("#disc-path", Input).value)
        label.update(f"Will scan: [bold]{loc.replace('[', chr(92) + '[')}[/bold]")

    def _on_discovery_source_changed(self, src: str) -> None:
        path_input = self.query_one("#disc-path", Input)
        was, self._disc_src_was = getattr(self, "_disc_src_was", LOCAL_SOURCE), src
        if src == LOCAL_SOURCE:
            path_input.placeholder = "Folder on this computer, e.g. /mnt/usb/backups (blank = home folder)"
            if not path_input.value.startswith(("/", "~")):
                path_input.value = str(HOME)
        else:
            path_input.placeholder = f"Folder inside {src} (blank = whole remote), or use Browse…"
            if was != src and (path_input.value.startswith(("/", "~")) or is_rclone_remote(path_input.value)):
                path_input.value = ""
        self._update_discovery_target()

    def on_input_changed(self, event: Input.Changed) -> None:
        if event.input.id == "disc-path":
            self._update_discovery_target()

    def on_input_submitted(self, event: Input.Submitted) -> None:
        if event.input.id == "cfgbak-folder":
            self._cfgbak_list_archives()

    def _discovery_browse(self) -> None:
        src = self._discovery_source()
        if not src:
            self.set_status("Pick a source (local disk or a remote) first, then Browse.")
            return
        path_input = self.query_one("#disc-path", Input)
        start = path_input.value.strip()
        if src != LOCAL_SOURCE and is_rclone_remote(start):
            start = start.split(":", 1)[1] if start.startswith(src) else ""
        label = "Local disk" if src == LOCAL_SOURCE else src

        def handle(chosen: str | None) -> None:
            if chosen is None:
                return
            path_input.value = chosen
            self._update_discovery_target()
            self.set_status(f"Folder set to {source_location(src, chosen)} — click Scan.")

        self.push_screen(FolderBrowserModal(src, label, start, show_files=True), handle)

    def _find_backups_on_selected_remote(self) -> None:
        """Open the scan page with this remote chosen as the source — but don't scan yet.

        Scanning a whole remote can take a long time, so the user picks a folder first
        (type it, or use Browse…) and then presses Scan.
        """
        r = self._table_row("remotes-table", self.remotes_list)
        if not r:
            self.set_status("Select a remote row first.")
            return
        self._switch_to_view("view-discover")
        self.query_one("#disc-path", Input).value = ""
        # Chosen by the same step that fills the list, however late that comes: choosing after a fixed wait ended the app
        # on a slow computer, where the list was still empty.
        self._disc_pick = r["name"]
        self._refresh_discovery_remotes()
        # Runs after the view switch's own focus change, so the Browse button ends up focused.
        self.call_after_refresh(lambda: self.query_one("#btn-disc-browse", Button).focus())
        self.set_status(
            f"Source set to {r['name']} — choose a folder (type it or press 📂 Browse…), then press 🔎 Scan."
        )

    def _discovery_scan_clicked(self) -> None:
        src = self._discovery_source()
        path = self.query_one("#disc-path", Input).value.strip()
        if src:
            loc = source_location(src, path)
        elif path:
            loc = path if is_rclone_remote(path) else os.path.expanduser(path)
        else:
            loc = ""
        if not loc:
            self.set_status("Pick a source (local disk or a remote) to scan.")
            return
        try:
            depth = max(1, min(12, int(self.query_one("#disc-depth", Input).value or "5")))
        except ValueError:
            depth = 5
        self._start_discovery([loc], depth)

    def _start_discovery(self, locations: list[str], depth: int = 5) -> None:
        if self.current_view != "view-discover":
            self._switch_to_view("view-discover")
        if not self.require_deps("view-discover"):
            return
        if self._disc_cancel is not None:
            self._disc_cancel.set()  # stop a scan that's still running before starting another
        t = self.query_one("#disc-table", DataTable)
        t.clear()
        t.add_row("…", ", ".join(locations), f"Scanning (depth {depth})…", "")
        self.discovery_results = []
        self._disc_cancel = threading.Event()
        self._disc_progress = {
            "started": time.monotonic(), "index": 0, "total": len(locations), "depth": depth,
            "phase": "Starting rclone…", "seen": 0, "last": "",
            "deadline": time.monotonic() + DISCOVERY_TIMEOUT_SECONDS,
        }
        self.query_one("#disc-progress-row").remove_class("hidden")
        self.query_one("#disc-progress-label").remove_class("hidden")
        self.query_one("#btn-disc-scan", Button).disabled = True
        if self._disc_timer is None:
            self._disc_timer = self.set_interval(0.5, self._render_discovery_progress)
        else:
            self._disc_timer.resume()
        self._render_discovery_progress()
        self.discover_worker(locations, depth, self._disc_progress, self._disc_cancel)

    def _render_discovery_progress(self) -> None:
        p = self._disc_progress
        if not p:
            return
        now = time.monotonic()
        elapsed = _format_elapsed(now - p["started"])
        remaining = _format_elapsed(max(0.0, p["deadline"] - now))
        where = f"location {p['index']}/{p['total']} · " if p["total"] > 1 else ""
        last = p.get("last", "")
        if len(last) > 70:
            last = "…" + last[-69:]
        cancelling = self._disc_cancel is not None and self._disc_cancel.is_set()
        lines = [
            f"[bold]{'Cancelling…' if cancelling else p['phase']}[/bold]",
            f"{where}elapsed [cyan]{elapsed}[/cyan] · gives up in {remaining} · depth {p['depth']} · "
            f"[green]{p.get('seen', 0)}[/green] backup-marker file(s) seen so far",
        ]
        if last:
            lines.append(f"[dim]last seen: {last.replace('[', chr(92) + '[')}[/dim]")
        self.query_one("#disc-progress-label", Label).update("\n".join(lines))
        self.set_status(f"🔎 Scanning… {elapsed} elapsed, {p.get('seen', 0)} marker file(s) seen")

    def _discovery_cancel(self) -> None:
        if self._disc_cancel is not None and not self._disc_cancel.is_set():
            self._disc_cancel.set()
            self._render_discovery_progress()
        else:
            self.set_status("No scan is running.")

    @work(thread=True, exclusive=True, group="discover")
    def discover_worker(self, locations: list[str], depth: int, progress: dict, cancel: threading.Event) -> None:
        results: list[dict] = []
        errors: list[str] = []
        for i, loc in enumerate(locations, start=1):
            if cancel.is_set():
                break
            progress["index"] = i
            found, err = discover_backups(loc, self.state, depth, progress=progress, cancel=cancel)
            results.extend(found)
            if err:
                errors.append(f"{loc}: {err}")
        self.call_from_thread(self._show_discovery_results, results, errors, cancel)

    def _show_discovery_results(self, results: list[dict], errors: list[str],
                                cancel: threading.Event | None = None) -> None:
        if cancel is not None and cancel is not self._disc_cancel:
            return  # results from a scan that was superseded by a newer one
        elapsed = _format_elapsed(time.monotonic() - self._disc_progress.get("started", time.monotonic()))
        self._disc_progress = {}
        self._disc_cancel = None
        if self._disc_timer is not None:
            self._disc_timer.pause()
        self.query_one("#disc-progress-row").add_class("hidden")
        self.query_one("#disc-progress-label").add_class("hidden")
        self.query_one("#btn-disc-scan", Button).disabled = False
        if cancel is not None and cancel.is_set():
            errors = [e for e in errors if not e.endswith("cancelled")]
            self.set_status(f"✖ Scan cancelled after {elapsed} — showing anything found so far.")
        self.discovery_all = results
        self._render_discovery_rows(errors, cancel)
        if cancel is not None and cancel.is_set():
            return
        msg = f"🔎 Found {len(results)} backup location(s) in {elapsed}."
        if errors:
            msg += f" ⚠️ Not complete: {'; '.join(errors)[:200]}"
        self.set_status(msg + (" Select one and click 'Import Selected'." if results else ""))

    def _render_discovery_rows(self, errors: list[str] | None = None, cancel=None) -> None:
        """Results filtered by the Show: choice (the Restic / Borg / … pages open it pre-filtered)."""
        errors = errors or []
        try:
            kind = str(self.query_one("#disc-filter", Select).value)
        except Exception:
            kind = "all"
        results = [r for r in getattr(self, "discovery_all", [])
                   if kind == "all" or str(r.get("tool", "")).lower().startswith(kind)]
        self.discovery_results = results
        t = self.query_one("#disc-table", DataTable)
        t.clear()
        for r in results:
            t.add_row(r["tool"], r["location"], r["detail"], "✅ Yes" if r.get("import") else "—")
        if results and errors:
            t.add_row("⚠️", "Not everything could be read", "; ".join(errors), "")
        if not results:
            was_cancelled = cancel is not None and cancel.is_set()
            hidden = len(getattr(self, "discovery_all", [])) - len(results)
            t.add_row("-", "Scan cancelled — nothing found yet" if was_cancelled else
                      (f"Nothing of this kind ({hidden} other result(s) hidden by Show:)" if hidden else
                       "No existing backups found"),
                      "; ".join(errors) or ("" if was_cancelled else "Try a deeper scan or a sub-path"), "")

    def _open_repo_finder(self, kind: str) -> None:
        """Restic / Borg / Kopia / Tar pages: open the backup finder showing only that kind."""
        self.nav_cat = "cat-tools"
        self._switch_to_view("view-discover")
        try:
            self.query_one("#disc-filter", Select).value = kind
        except Exception:
            pass
        self._render_discovery_rows()
        self.set_status(f"Pick a local disk or remote (and folder), then 🔎 Scan — only {kind} backups are shown; "
                        "Import Selected adds one as a job.")

    def _discovery_import_selected(self) -> None:
        r = self._table_row("disc-table", self.discovery_results)
        if not r:
            return
        if not r.get("import"):
            self.set_status(f"Can't import this one: {r['detail']}")
            return
        tool = r["tool"]
        prefill = dict(r["import"])
        if tool == "restic":
            def handle_restic(res: dict | None) -> None:
                if res:
                    self._save_restic_entry(res)

            def new_job() -> None:
                self._switch_to_view("view-restic")
                self.push_screen(ResticJobModal(prefill=prefill), handle_restic)

            jobs = self.state.get("restic_jobs", [])
            if not jobs:
                new_job()
                return

            def chosen(v: dict | None) -> None:
                if not v:
                    return
                if v["target"] == "__new__":
                    new_job()
                    return
                job = next((j for j in jobs if j["name"] == v["target"]), None)
                if job:
                    self._switch_to_view("view-restic")
                    self._restic_add_destination(job, {"repo": prefill["repo"], "import_existing": True})

            self.push_screen(FormModal("📥 Import Restic Repository", [
                {"kind": "note", "value": f"Found a Restic repository at [bold]{prefill['repo']}[/bold]."},
                {"kind": "select", "id": "target", "label": "Use it for:",
                 "options": [("A new backup job", "__new__")] + [
                     (f"An extra destination of job '{j['name']}' ({sources_display(j)})", j["name"]) for j in jobs],
                 "value": "__new__"},
            ], "Continue", "primary"), chosen)
        elif tool in BACKUP_ENGINES:
            jobs = self._engine_jobs(tool)
            label = BACKUP_ENGINES[tool]["label"]

            def new_engine_job() -> None:
                self._switch_to_view(BACKUP_ENGINES[tool]["view"])
                self._open_backup_job_modal(tool, prefill=prefill)

            if not jobs or not prefill.get("repo"):
                new_engine_job()
                return

            def chosen_engine(v: dict | None) -> None:
                if not v:
                    return
                if v["target"] == "__new__":
                    new_engine_job()
                    return
                job = next((j for j in jobs if j["name"] == v["target"]), None)
                if job:
                    self._switch_to_view(BACKUP_ENGINES[tool]["view"])
                    self._add_destination(tool, job, {"repo": prefill["repo"], "import_existing": True})

            self.push_screen(FormModal(f"📥 Import {label} Backup", [
                {"kind": "note", "value": f"Found a {label} backup at [bold]{prefill['repo']}[/bold]."},
                {"kind": "select", "id": "target", "label": "Use it for:",
                 "options": [("A new backup job", "__new__")] + [
                     (f"An extra destination of job '{j['name']}' ({sources_display(j)})", j["name"]) for j in jobs],
                 "value": "__new__"},
            ], "Continue", "primary"), chosen_engine)
        elif tool == "clonezilla":
            locs = self.state.setdefault("clonezilla_locations", [])
            if prefill["location"] not in locs:
                locs.append(prefill["location"])
                save_state(self.state)
            self._switch_to_view("view-clonezilla")
            self.set_status(f"✅ Added {prefill['location']} as a Clonezilla image location.")

