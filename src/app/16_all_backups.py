    # ----- 📋 All My Backups -----
    def _hub_refresh(self) -> None:
        rows = hub_rows(self.state)
        self.hub_items = rows
        try:
            t = self.query_one("#hub-table", DataTable)
        except Exception:
            return
        t.clear()
        for r in rows:
            # (an address with a login in it is shown without the login — on screen as in the logs)
            where = _no_login(r["where"][0]) + (f"  (+{len(r['where']) - 1} more)" if len(r["where"]) > 1 else "")
            t.add_row("…", r["name"], r["tool"], r["what"][:40], where[:48], schedule_words(r["schedule"]), "…")
        if not rows:
            t.add_row("", "No backups yet — ➕ New Backup", "", "", "", "", "")
        try:
            self.query_one("#hub-summary", Label).update(f"{len(rows)} backup job(s) — checking their health…")
        except Exception:
            pass

        def w() -> None:
            by = {(h["kind_raw"], h["job"]["name"]): h for h in backup_health(self.state)}
            self.call_from_thread(self._hub_health, by)
        self.run_worker(w, thread=True, group="hub", exclusive=True)

    def _hub_health(self, by: dict) -> None:
        try:
            t = self.query_one("#hub-table", DataTable)
        except Exception:
            return
        rows = getattr(self, "hub_items", [])
        if t.row_count != len(rows):
            return
        bad = other = new = off = 0
        for i, r in enumerate(rows):
            h = by.get((r["kind"], r["job"].get("name")))
            flag, last = ("—", "—") if not h else (health_flag(h), fmt_age(h["age"]))
            bad += flag in ("❌", "⚠️")
            other += not h          # (replications, snapshots, Proxmox Backup: nothing here looked at how they're doing)
            new += flag == "○"
            off += flag == "⏸"       # (its timer or its check is switched off: nothing would say it's overdue)
            try:
                t.update_cell_at((i, 0), flag, update_width=True)   # (the ✅ / ⚠️ is wider than the "…" it replaces)
                t.update_cell_at((i, 6), last, update_width=True)
            except Exception:
                pass
        try:
            self.query_one("#hub-summary", Label).update(
                f"{len(rows)} backup job(s)" + (f" — {bad} need attention (Enter on one)" if bad else
                                                " — all healthy" if rows and not (other or new or off) else "")
                + (f" · {new} not run yet" if new else "")
                + (f" · {off} switched off" if off else "")
                + (f" · {other} not checked here (Enter on one to see how it's doing)" if other else ""))
        except Exception:
            pass

    def _open_job_key(self, key: str) -> None:
        """A run's job ("restic:docs", "borg:x", "br:plan") on its own page, its row picked — "🔧 Show Me the Job"."""
        kind, _s, name = key.partition(":")
        kind = {"br": "backrest"}.get(kind, kind)
        pools = {"restic": self.state.get("restic_jobs", []), "backrest": self.state.get("backrest_jobs", [])}
        jobs = pools.get(kind) or [j for j in self.state.get("backup_jobs", []) if j.get("engine", "borg") == kind]
        job = next((j for j in jobs if name in (j.get("name"), j.get("plan_id"))), None)
        if job:
            self._hub_goto({"kind": kind, "job": job})

    def _hub_goto(self, r: dict, bid: str = "") -> None:
        """Open the job on its own page with its row selected, and optionally press one of that page's buttons."""
        # (a save that ended since this page was drawn put a new object in the list, or the job is gone: the app ended)
        kind, job = r["kind"], current_job(self.state, r["kind"], r["job"])
        if job is None:
            self._result("📋 All My Backups", False, "That job isn't there any more, so nothing was done.")
            return
        view, table, idx = "", "", None
        if kind in ("restic", "backrest"):
            view, table = "view-restic", "restic-table"
            rj = self.state.get("restic_jobs", [])
            idx = rj.index(job) if kind == "restic" else len(rj) + self.state.get("backrest_jobs", []).index(job)
        elif kind in ("borg", "kopia", "tar"):
            view, table = f"view-{kind}", f"{kind}-table"
            idx = self._engine_jobs(kind).index(job)
        elif kind == "snapshot":
            view = "view-zfs-snap" if job.get("fs", "zfs") == "zfs" else "view-btrfs-snap"
        else:
            view = "view-servers"
        self._switch_to_view(view)
        if table and idx is not None:
            def sel() -> None:
                try:
                    self.query_one(f"#{table}", DataTable).move_cursor(row=idx)
                except Exception:
                    return
                if bid:
                    if bid == "btn-edit-restic":
                        self._edit_picked = True
                    try:
                        b = self.query_one(f"#{bid}", Button)
                        b.post_message(Button.Pressed(b))
                    except Exception:
                        pass
            self.call_after_refresh(sel)

    def _hub_row_menu(self) -> list:
        r = self._table_row("hub-table", getattr(self, "hub_items", []))
        if not r:
            return []
        kind, job = r["kind"], r["job"]

        def on_job(fn):     # (the job as it is when the entry is chosen: a save can end while this menu is open)
            def run() -> None:
                now = current_job(self.state, kind, job)
                if now is None:
                    self._result("📋 All My Backups", False, "That job isn't there any more, so nothing was done.")
                    return
                fn(kind, now)
            return run
        items = []
        if kind in ("restic", "backrest", "borg", "kopia", "tar"):
            run, edit, snaps, rest, dests = (("btn-run-restic", "btn-edit-restic", "btn-snap-restic",
                                              "btn-restic-restore", "btn-restic-dests") if kind in ("restic", "backrest")
                                             else tuple(f"btn-{kind}-{x}" for x in ("run", "edit", "list", "restore",
                                                                                   "dests")))
            items += [("▶ Back up now", lambda: self._hub_goto(r, run)),
                      ("✏️ Rename…", on_job(self._rename_job)),
                      ("✏️ Edit (folders, schedule, destinations on / off)", lambda: self._hub_goto(r, edit)),
                      ("📸 Snapshots / archives", lambda: self._hub_goto(r, snaps)),
                      ("♻️ Restore…", lambda: self._hub_goto(r, rest))]
            if kind != "backrest":
                items.append(("🗂️ Destinations…", lambda: self._hub_goto(r, dests)))
                items.append(("🧷 .sync markers — check, make or re-establish…", on_job(self._job_markers)))
                items.append(("🔍 What can it read? (permissions check)", on_job(self._access_check)))
            if (kind == "restic" and len(restic_repos(job)) > 1) or (kind == "backrest" and job.get("merged_plans")):
                items.append(("✂️ Split a destination off into its own job…", on_job(self._split_job)))
            if kind in ("restic", "borg", "kopia", "backrest"):
                items.append(("🔍 What changed between two backups…", on_job(self._diff_backups)))
            if kind in JOB_EXPORT_KINDS:
                items.append(("📤 Copy this job to another computer…", on_job(self._job_export)))
            items.append(("📄 What this made — its files & how to run it by hand", on_job(self._show_made)))
        elif kind == "replication":
            items.append(("🔁 Run / script / remove…", lambda: self._rep_actions(job)))
            items.append(("✏️ Rename…", lambda: self._rename_job(kind, job)))
        elif kind == "pbs":
            items.append(("📦 Run / script / remove…", self._srv_pbs_menu))
            items.append(("✏️ Rename…", lambda: self._rename_job(kind, job)))
        items.append(("↪ Open it on its own page", lambda: self._hub_goto(r)))
        return items

    def _hub_new(self) -> None:
        def where_step(what: str) -> None:
            if what in ("system", "pool", "pbs"):
                return advise(what, "")
            self._menu_fns("➕ New backup — where should it go?", [
                ("💾 A USB drive or another disk", lambda: advise(what, "disk")),
                ("☁️ A cloud account (any that rclone knows)", lambda: advise(what, "cloud")),
                ("🖥 A NAS / server / provider over SSH", lambda: advise(what, "ssh")),
                ("🏠 My own backup server (append-only)", lambda: self._srv_rest_new()),
                ("📂 Somewhere anyone can open without special software", lambda: advise(what, "anyone"))])

        def advise(what: str, where: str) -> None:
            recs = hub_new_backup_advice(what, where)
            opens = {"restic": lambda: self._hub_add("restic"), "borg": lambda: self._hub_add("borg"),
                     "kopia": lambda: self._hub_add("kopia"), "tar": lambda: self._hub_add("tar"),
                     "clonezilla": lambda: self._switch_to_view("view-clonezilla"),
                     "snapshot": lambda: self._switch_to_view("view-zfs-snap"),
                     "replication": lambda: self._rep_menu("zfs"), "pbs": self._srv_pbs_new}
            self._menu_fns("➕ New backup — the tool for it (the first is the one to pick if unsure)", [
                (("✅ " if i == 0 else "   ") + f"{t}: {why}", opens[tid]) for i, (tid, t, why) in enumerate(recs)])

        self._menu_fns("➕ New backup — what do you want to protect?", [
            ("📁 Folders and files (home, documents, photos, app data…)", lambda: where_step("files")),
            ("🗄 Databases and containers (dumped first, then backed up)", lambda: where_step("files")),
            ("💽 A whole disk / the whole system, bootable", lambda: where_step("system")),
            ("🧊 A ZFS / Btrfs pool (snapshots, replication)", lambda: where_step("pool")),
            ("📦 To my Proxmox Backup Server", lambda: where_step("pbs")),
            ("🚀 Not sure — walk me through it (a short guide)", self._firstrun_guide)])

    def _hub_add(self, kind: str) -> None:
        self._switch_to_view("view-restic" if kind == "restic" else f"view-{kind}")
        bid = "btn-add-restic" if kind == "restic" else f"btn-{kind}-add"

        def press() -> None:
            try:
                b = self.query_one(f"#{bid}", Button)
                b.post_message(Button.Pressed(b))
            except Exception:
                self.set_status(f"Open {kind} and use + Add.")
        self.call_after_refresh(press)

    # ----- ✏️ rename -----
    def _rename_job(self, kind: str, job: dict) -> None:
        old = job.get("plan_id") if kind == "backrest" else job["name"]
        # (its own names and tags are fine: renaming back to its old name files new backups with the old ones)
        taken = taken_job_names(self.state, but=job)
        fields = [
            {"kind": "note", "value": (f"[bold]{old}[/bold] — the new name is used for its script, timer, logs and "
                                       "password file. Its backups stay exactly where they are and keep their "
                                       "history (they stay filed under the old tag / prefix), retention keeps "
                                       "working on all of them." if kind != "backrest" else
                                       f"[bold]{old}[/bold] — a migrated Backrest plan: this changes the name shown "
                                       "everywhere; its files, tags and history stay as they are.")},
            {"kind": "input", "id": "new", "label": "New name:", "value": old}]

        def validate(v: dict) -> str | None:
            n = v["new"].strip()
            if not re.match(r"^[A-Za-z0-9][A-Za-z0-9_.-]{0,62}$", n):
                return "Letters, digits, - _ . only (no spaces), up to 63 characters."
            if n != old and n in taken:
                return name_taken_note(self.state, n) or f"There's already a job called {n}."
            return None

        def go(v: dict | None) -> None:
            nonlocal job
            if not v or v["new"].strip() == old:
                return
            new = v["new"].strip()
            now = current_job(self.state, kind, job)
            if now is None:
                self._result("✏️ Rename", False, "That job isn't there any more, so nothing was done.")
                return
            job, unsaved = now, False
            if kind == "backrest":
                job["plan_id"] = new
                save_state(self.state)
                log_activity("Rename", f"Backrest plan {old} → {new}")
                self.refresh_all()
                self.set_status(f"✏️ Renamed: {old} → {new}")
                return
            if kind == "pbs":
                remove_pbs_job(job)
                job["name"] = new
                ok, msg = install_pbs_job(job)
            elif kind == "replication":
                # (checked BEFORE the old one is removed: a refused install left the replication gone)
                why = rep_names_problem({**job, "name": new})
                if why:
                    self._result("✏️ Rename", False, f"Not renamed: {why}. It keeps running as it was.")
                    return
                if not self._prime_sudo():
                    return
                remove_replication(job, new)
                job["name"] = new
                ok, msg = install_replication(job)
            else:
                busy = repo_activity(self.state, {r["repo"] for r in restic_repos(job)})
                if busy:
                    self._result("✏️ Rename", False, f"It's running right now:\n{busy_text(busy)}\n\nRename it when "
                                 "it's finished (its files are in use).")
                    return
                files = [p for p in (backup_script_path(kind, old), SYSTEMD_USER_DIR / f"{job_stem(kind, job)}.timer") if p.exists()]
                try:
                    notes = rename_backup_job(self.state, kind, job, new)
                except OSError as e:
                    if job["name"] == old and not all(p.exists() for p in files):
                        self._result("✏️ Rename", False, f"Not renamed: {e.strerror or e}. ⚠️ Some of its files are gone already, so "
                                     f"'{old}' doesn't run now: open it with ✏️ Edit and save it.")
                        return
                    if job["name"] == old:
                        self._result("✏️ Rename", False, f"Not renamed: {e.strerror or e}. It stays '{old}' and runs as before.")
                        return
                    notes = [f"⚠️ not everything could be moved to the new name: {e}"]
                try:
                    ok, msg = self._regenerate_job(kind, job)
                except OSError as e:
                    ok, msg = False, (f"⚠️ Its script and schedule couldn't be written ({e.strerror or e}), so it doesn't run now: make room, "
                                      "then open the job with ✏️ Edit and save it.")
                try:
                    if job.get("pre_steps"):
                        install_pre_hook(kind, job)
                    if (job.get("check") or {}).get("enabled"):
                        install_check(kind, job, self.state)
                    if (job.get("drill") or {}).get("enabled"):
                        install_drill_timer(kind, job)
                except OSError as e:      # (the new name is still saved below: the app ended here, with the old one in the settings)
                    unsaved = True
                    notes.append(f"⚠️ its steps before a backup, check or restore drill couldn't be written ({e.strerror or e}): make "
                                 "room, then open the job with ✏️ Edit and save it.")
                msg = (msg + ("\n" + "\n".join(notes) if notes else ""))
            try:
                save_state(self.state)
            except OSError as e:
                unsaved, msg = True, f"{msg}\n⚠️ The settings file can't be written: {e.strerror or e}. Make room before you close backupmanager."
            log_activity("Rename", f"{job_title(kind, job) if kind in ('restic', 'borg', 'kopia', 'tar') else kind} "
                         f"{old} → {new}", msg)
            self.refresh_all()
            self._result("✏️ Renamed", (ok or "timer" in msg) and not unsaved, f"{old} → {new}\n\n{msg}")
        self.push_screen(FormModal(f"✏️ Rename '{old}'", fields, "Rename", "primary", validate), go)

