    # ----- 📄 What each job made · ✋ hand edits · 🩺 doctor -----
    def _row_job(self, table_id: str) -> tuple[str, dict] | None:
        """The job behind the selected row of a job table (for '📄 What this made')."""
        try:
            if table_id == "restic-table":
                row = self.query_one("#restic-table", DataTable).cursor_row
                rj = self.state.get("restic_jobs", [])
                if row is not None and 0 <= row < len(rj):
                    return "restic", rj[row]
                br = self._restic_row_backrest_job()
                return ("backrest", br) if br else None
            for e in ("borg", "kopia", "tar"):
                if table_id == f"{e}-table":
                    row = self.query_one(f"#{e}-table", DataTable).cursor_row
                    jobs = self._engine_jobs(e)
                    return (e, jobs[row]) if row is not None and 0 <= row < len(jobs) else None
            if table_id == "syncs-table":
                j = self._selected_sync_job(quiet=True)
                return ("sync", j) if j else None
            if table_id == "mounts-table":
                row = self.query_one("#mounts-table", DataTable).cursor_row
                ms = self.state.get("mounts", [])
                return ("mount", ms[row]) if row is not None and 0 <= row < len(ms) else None
            if table_id == "cfgbak-sched-table":
                j = self._cfgbak_sched_selected()
                return ("cfgbak", j) if j else None
        except Exception:  # noqa: BLE001
            return None
        return None

    def _show_made(self, kind: str, job: dict) -> None:
        self._show_text(f"📄 {job_title(kind, job)}", artifacts_text(self.state, kind, job))

    def _hand_edit_prompt(self, ev: dict) -> None:
        p, copy, name = ev["path"], ev["copy"], os.path.basename(ev["path"])

        def diff() -> None:
            rc, out = _run_quiet(["diff", "-u", copy, p], timeout=20)
            self._show_text(f"🔍 {name}: your version (−) → backupmanager's (+)", out or "No differences.")

        def mine(pin: bool = True) -> None:
            try:
                data = Path(copy).read_bytes()
                mode = os.stat(p).st_mode & 0o777
                if ev.get("root"):
                    if not self._prime_sudo():
                        return
                    ok, err = _sudo_install_bytes(data, Path(p), mode)
                    if not ok:
                        raise OSError(err)
                else:
                    put_file(p, data, mode)
            except OSError as e:
                self._result("✋ Your version", False, f"Couldn't put it back: {e}")
                return
            db = _gen_db()
            db.setdefault("pinned", {})[p] = True if pin else db.get("pinned", {}).get(p, False)
            _gen_save(db)
            if p.endswith((".service", ".timer")):
                _run_quiet(["sudo", "-n", "systemctl", "daemon-reload"] if ev.get("root") else
                           ["systemctl", "--user", "daemon-reload"], timeout=20)
            self._result("✋ Your version", True, f"{p} is your version again" + (
                ", and backupmanager will keep it from now on (it still saves the job's settings — just not into "
                "this file; Setup Doctor shows it as ✋)." if pin else "."))

        def unpin() -> None:
            db = _gen_db()
            db.get("pinned", {}).pop(p, None)
            _gen_save(db)
            self.set_status(f"🔓 {name}: backupmanager writes it again next time the job is saved.")
        if ev.get("pinned"):
            self._menu_fns(f"✋ {ev['job']}: kept your edited {name}\n(you asked to always keep it — the job's new "
                           "settings weren't written into it)", [
                               ("👍 Fine", lambda: None),
                               ("🔓 Stop keeping my version (let backupmanager write it next time)", unpin)])
            return
        self._menu_fns(f"✋ You had edited {name} by hand ({ev['job']}).\nSaving the job rewrote it; your version is "
                       f"kept as {copy}.", [
                           ("🔍 Show the differences", diff),
                           ("↩ Put my version back — and always keep it", lambda: mine(True)),
                           ("↩ Put my version back this once", lambda: mine(False)),
                           ("✅ Use the new one (my copy stays where it is)", lambda: None)])

    def _doctor_run(self) -> None:
        try:
            self.query_one("#doctor-summary", Label).update("🩺 Checking…")
        except Exception:
            return
        self._doctor_worker()

    @work(thread=True, exclusive=True, group="doctor")
    def _doctor_worker(self) -> None:
        try:
            rows = doctor_checks(self.state)
        except Exception as e:  # noqa: BLE001
            rows = [{"sev": "❌", "job": "Setup doctor", "problem": f"the check itself failed: {e}", "fix": "",
                     "kind": "", "ref": {}, "action": ""}]
        self.call_from_thread(self._doctor_show, rows)

    def _doctor_show(self, rows: list) -> None:
        order = {"❌": 0, "⚠️": 1, "🧭": 2, "🔀": 3, "ℹ️": 4, "✋": 5}
        rows.sort(key=lambda r: order.get(r["sev"], 3))
        self._doctor_rows = rows
        try:
            t = self.query_one("#doctor-table", DataTable)
        except Exception:
            return
        t.clear()
        for r in rows:
            t.add_row(r["sev"], r["job"][:40], r["problem"][:90], r["fix"][:40])
        n_jobs = len(all_jobs(self.state))
        bad = sum(1 for r in rows if r["sev"] in ("❌", "⚠️"))
        if not rows:
            t.add_row("○" if not n_jobs else "✅", "", "No backups yet — 🚀 Set Up a Backup (Home)" if not n_jobs
                      else f"All {n_jobs} job(s) check out.", "")
        self.query_one("#doctor-summary", Label).update(
            ("No backups yet — nothing to check. 🚀 Set Up a Backup is on the Home page" if not n_jobs and not bad
             else f"✅ All {n_jobs} job(s) check out" if not bad else f"{bad} problem(s) across {n_jobs} job(s)")
            + (f" · ✋ {sum(1 for r in rows if r['sev'] == '✋')} file(s) edited by hand" if any(
                r["sev"] == "✋" for r in rows) else "") + f" — checked {time.strftime('%H:%M')}.")

    def _doctor_row_menu(self) -> list:
        r = self._table_row("doctor-table", getattr(self, "_doctor_rows", []) or [])
        if not r:
            return []
        # (owner, 2026-12-12: the table cuts a finding off — the whole of it, first, on every row)
        full = [("📖 Read the whole finding", lambda: self._show_text(
            f"{r.get('sev', '')} {r.get('job', '')}",
            f"{r.get('sev', '')} {r.get('job', '')}\n\nWhat's wrong:\n{r.get('problem', '')}\n\n"
            f"What to do:\n{r.get('fix', '') or '-'}"))]
        if not r.get("kind"):
            return full
        kind, job, act = r["kind"], r["ref"], r["action"]
        items = list(full)
        if act.startswith("guest:"):          # (a guest of the retired Back Up Someone Else Here)
            g = next((x for x in hfo_leftover_guests(self.state) if x["name"] == act[6:]), None)
            return full + ([("🚫 Revoke it — its key goes, its account is locked (data kept)",
                             lambda: self._hfo_revoke(g))] if g else [])
        if act.startswith("pwsaved:"):        # (the guide's password, not saved elsewhere yet)
            name = act[8:]
            jb = next((j for j in self.state.get("restic_jobs", []) + self.state.get("backup_jobs", [])
                       if j.get("name") == name), None)
            eng = "restic" if jb in self.state.get("restic_jobs", []) else (jb or {}).get("engine", "restic")
            if jb and jb.get("password_file"):
                items.append(("🔑 Show its password and save it now…", lambda: self._firstrun_password(
                    jb, name, eng, then=self._doctor_refresh_safe)))

            def saved() -> None:
                self.state["pw_unsaved"] = [x for x in self.state.get("pw_unsaved") or [] if x != name]
                save_state(self.state)
                self._doctor_refresh_safe()
            items.append(("✅ It's saved now (somewhere that isn't this computer)", saved))
            return items
        if act == "brmoved":
            def moved() -> None:
                plans = {br_plan_key(j) for j in self.state.get("backrest_jobs") or [] if j.get("timer_enabled", True)}
                self.state["br_moved_ok"] = sorted(plans | set(self.state.get("br_moved_ok") or []))
                save_state(self.state)
                self._doctor_refresh_safe()
            return items + [("✅ Backrest doesn't run these plans any more", moved)]
        if act:
            items.append(((f"🔀 {r['fix']}…" if act.startswith(("merge:", "msync:", "markers")) else f"🔧 {r['fix']}"),
                          lambda: self._doctor_fix(kind, job, act)))
        if isinstance(job, dict) and job:   # (a finding about the computer, not a job: nothing it "made")
            items.append(("📄 What this job made — files & how to run it by hand", lambda: self._show_made(kind, job)))
        if act != "regen" and kind in ("restic", "borg", "kopia", "tar", "sync", "backrest", "snapshot", "cfgbak"):
            items.append(("🔄 Rewrite all of this job's files from its settings", lambda: self._doctor_fix(kind, job, "regen")))
        return items

    def _rclone_pass_form(self) -> None:
        """Store the encrypted rclone config's password for jobs that run without you (checked first)."""
        have = RCLONE_PASS_FILE.exists()
        fields = [{"kind": "note", "value":
                   "Your rclone settings are encrypted, so rclone asks for their password — and a job that runs on its "
                   "own (a schedule, real-time sync) can't type it. Stored here, those jobs can open them.\n\n"
                   "What that means: the password goes into a file only your user can read (and root's jobs get "
                   "root's own copy). Anything running as you could read it — the same as an unencrypted rclone "
                   "config. What the encryption still protects: copies of the settings that leave this computer "
                   "(config backups without passwords, a disk taken out). It's never put on a command line."},
                  {"kind": "input", "id": "pw", "label": "The rclone config password:", "value": "", "password": True}]
        if have:
            fields.append({"kind": "checkbox", "id": "drop", "value": False,
                           "label": "Remove the stored password instead (jobs that run on their own then fail again)"})

        def validate(v: dict) -> str | None:
            if v.get("drop"):
                return None
            if not shutil.which("rclone"):
                return "rclone isn't installed here — nothing to check the password with."
            if not v.get("pw"):
                return "Type the password (or tick 'Remove')."
            if not rclone_pass_check(v["pw"]):
                return "That password doesn't open your rclone settings — nothing was stored."
            return None

        def go(v: dict | None) -> None:
            if not v:
                return
            rclone_pass_save(None if v.get("drop") else v["pw"])
            if v.get("drop"):   # (root's copy too — whether or not any job of root's uses it now)
                subprocess.run(["sudo", "-n", "rm", "-f", str(ROOT_RCLONE_PASS)], capture_output=True)
            log_activity("Settings", "rclone config password " + ("removed" if v.get("drop") else "stored") +
                         " for jobs that run without you")
            # (every job's files written again: scripts made before this version don't read it yet; root's copy too)
            self._settings_format_rewrite()
        self.push_screen(FormModal("🔑 rclone settings password for jobs", fields, "Save",
                                   "primary", validate), go)

    def _doctor_fix(self, kind: str, job: dict, act: str) -> None:
        now = current_job(self.state, kind, job)
        if now is None:      # (written again, it ran with no page showing it)
            self._result("🩺 Setup Doctor", False, "That job isn't there any more, so nothing was done. The list is checked again.")
            self._doctor_run()
            return
        job = now
        ok, msg = True, ""
        if act.startswith("merge:"):
            _m, mk, nm = act.split(":", 2)
            other = next((j for j in self._jobs_of(mk) if j["name"] == nm and
                          (mk == "restic" or j.get("engine") == mk)), None)
            if other:
                self._merge_dialog(job, other, mk)
            return
        if act == "labdown":
            self._lab_leftovers_remove()
            return
        if act == "crumbfind":
            self._crumb_find()
            return
        if act == "zfsunlock":
            self._zfs_unlock()
            return
        if act == "rclonepass":
            self._rclone_pass_form()
            return
        if act == "rewrite-all":
            self._settings_format_rewrite()
            return
        if act == "brsecretcopy":
            if self._prime_sudo():
                ok, msg = br_secret_copy_refresh()
                self._result("🔒 Imported plans' passwords", ok, (f"{msg}. The scheduled config backup holds them from now on; "
                             "the copy is in a folder only you can read, and it's kept current while the app has your password."
                             if ok else f"They couldn't be copied: {msg}."))
                self._doctor_refresh_safe()
            return
        if act == "sudocheck":     # (sudo asked once: the Doctor can then look at root's files of every root job)
            if self._prime_sudo():
                self._doctor_refresh_safe()
                self.set_status("🔍 Root's files of every root job checked — a missing one shows as ❌. (A later check "
                                "needs sudo again once it has forgotten your password, usually after 15 minutes.)")
            return
        if act == "markers":
            self._job_markers(kind, job)
            return
        if act in ("totimer", "totimer!"):   # a sync on cron → a systemd timer: the timer first, then its cron line goes
            if act == "totimer" and job.get("trigger") == "cron-user" and shutil.which("loginctl") and \
                    not linger_enabled():
                # (cron runs it whether or not you're logged in; your own timers don't, without lingering)
                self._confirm(
                    "Runs only while you're logged in",
                    "Your crontab runs this sync even when nobody is logged in. A timer of your own only runs while "
                    "you are (a run missed meanwhile happens when you log in), unless lingering is on for your "
                    "account. On a server, turn it on first:\n\n  sudo loginctl enable-linger $USER\n\nthen move "
                    "it. Or move it now if you're always logged in here (a desktop), or keep it on cron.",
                    "Move it anyway", lambda: self._doctor_fix(kind, job, "totimer!"), "warning")
                return
            if job.get("trigger") == "cron-root" and not self._prime_sudo():
                return
            old = dict(job)
            job["scheduler"] = "timer"
            ok, msg = apply_sync_job(self.state, job, old)
            if not ok:
                job["scheduler"] = "cron"
            save_state(self.state)
            self._result("Moved to a systemd timer" if ok else "Not moved", ok, msg)
            self._doctor_refresh_safe()
            return
        if act.startswith("msync:"):
            other = next((j for j in self.state.get("syncs", []) if j["id"] == act[6:]), None)
            if other:
                self._merge_sync_dialog(job, other)
            return
        try:
            if act in ("regen", "timeron"):
                if (kind == "snapshot" or _root_hook(kind, job)) and not self._prime_sudo():
                    return
                was = {k: job[k] for k in ("timer_enabled", "timer_disabled") if k in job}
                if act == "timeron":      # (switched off on purpose: its timer file is gone, so it's written again)
                    job["timer_enabled"] = True
                    job.pop("timer_disabled", None)
                if kind in ("restic", "borg", "kopia", "tar"):
                    ok, msg = write_whole_job(kind, job, self.state)
                elif kind == "sync":
                    ok, msg = apply_sync_job(self.state, job)
                elif kind == "backrest":
                    ok, msg = install_br_job(job, None)
                    save_state(self.state)
                elif kind == "snapshot":
                    ok, msg = generate_snapshot_job(job)
                elif kind == "cfgbak":
                    ok, msg = write_cfgbak_job_units(job)
                elif kind == "mount":
                    if mount_unit_ours(job) is False:
                        ok, msg = False, (f"{mount_unit_path(job)} isn't a service backupmanager made, so it isn't written again. Change it "
                                          "there by hand.")
                    else:
                        job.update(mount_with_own_flags(job))
                        generate_mount_service(job)
                        run_systemctl_user("daemon-reload")
                        msg = "Mount service rewritten."
                if ok and kind in ("sync", "backrest") and job.get("pre_steps"):
                    okp, msgp = install_pre_hook(kind, job)
                    ok, msg = okp, msg if okp else msgp
                if act == "timeron":
                    if ok:
                        br_runs_again(job, self.state)
                        save_state(self.state)
                    else:
                        job.pop("timer_enabled", None)
                        job.update(was)
                bad = rewrite_side_files(kind, job, self.state)
                ok, msg = ok and not bad, "\n".join([msg, *bad])
            elif act.startswith("chmod:"):
                os.chmod(act[6:], 0o600)
                msg = f"{act[6:]} is private again (600)."
            elif act.startswith("mkdir:"):
                os.makedirs(act[6:], exist_ok=True)
                msg = f"Created {act[6:]}."
            elif act.startswith(("enable:", "start:", "log:")):
                verb, scope, unit = act.split(":", 2)
                pre = ["systemctl", "--user"] if scope == "user" else ["sudo", "-n", "systemctl"]
                if scope != "user" and not self._prime_sudo():
                    return
                if verb == "log":
                    jp = ["journalctl", "--user"] if scope == "user" else ["sudo", "-n", "journalctl"]
                    rc, out = _run_quiet(jp + ["-u", unit, "-n", "80", "--no-pager"], timeout=30)
                    self._show_text(f"📜 {unit}", out)
                    return
                if verb == "enable":
                    _run_quiet(pre + ["reset-failed", unit], timeout=20)
                    rc, out = _run_quiet(pre + ["enable", "--now", unit], timeout=60)
                else:
                    rc, out = _run_quiet(pre + ["start", unit], timeout=60)
                ok, msg = rc == 0, (f"{unit} is on." if rc == 0 else out.strip()[-300:])
                side = kind in ("restic", "borg", "kopia", "tar", "backrest", "sync") and unit in (
                    f"{check_unit_base(kind, job)}.timer", f"{drill_unit_base(kind, job)}.timer")
                # (the job's own timer only: turning its check on set the backup's switch too, and the next save started that)
                if ok and verb == "enable" and unit.endswith(".timer") and isinstance(job, dict) and not side:
                    job["timer_enabled"] = True       # remembered: saving the job keeps it on
                    job.pop("timer_disabled", None)
                    br_runs_again(job, self.state)
                    save_state(self.state)
        except Exception as e:  # noqa: BLE001
            ok, msg = False, str(e)
        self._result("🔧 Fix", ok, msg or "Done.")
        self._doctor_run()

    def _doctor_files(self) -> None:
        """One window: every job, and every plain file each one is made of (no list to pick from first)."""
        jobs = all_jobs(self.state)
        if not jobs:
            self._result("📄 Files", True, "No jobs yet.")
            return
        self.set_status("📄 Collecting every job's files…")
        self._doctor_files_worker()

    @work(thread=True, exclusive=True, group="doctor-files")
    def _doctor_files_worker(self) -> None:
        parts = []
        for k, j in all_jobs(self.state):
            try:
                body = artifacts_text(self.state, k, j).split("\n\nEdit any of these by hand")[0]
            except Exception as e:  # noqa: BLE001
                body = f"{job_title(k, j)}: couldn't list its files ({e})"
            parts.append("━" * 70 + "\n" + body)
        text = (f"{len(parts)} job(s). Each one is made of plain files that keep working without backupmanager. "
                "Scroll for every job; Enter on a job on its own page shows just that one. Edit any of "
                "these by hand if you like — backupmanager keeps a copy of your version before rewriting one.\n\n"
                + "\n\n".join(parts))
        self.call_from_thread(self._show_text, "📄 Every job's files", text)

    # ----- 🕘 Activity Log -----
    def _act_refresh(self) -> None:
        try:
            t = self.query_one("#act-table", DataTable)
        except Exception:
            return
        items = activity_items()
        flt = getattr(self, "_act_filter", "")
        if flt:
            items = [a for a in items if flt in a.get("area", "") or flt in a.get("what", "")]
        self._act_rows = items
        t.clear()
        icons = {"trash": "♻", "fw": "🛡", "file": "📄", "state": "↩"}
        for a in items:
            t.add_row(time.strftime("%Y-%m-%d %H:%M", time.localtime(a.get("t", 0))), a.get("area", "")[:24],
                      a.get("what", "")[:110], " ".join(dict.fromkeys(icons.get(l.get("type"), "") for l in
                                                                       a.get("links", []))))
        if not items:
            t.add_row("", "", "Nothing yet — every change made here is listed (newest first).", "")
        try:
            self.query_one("#act-summary", Label).update(
                f"{len(items)} change(s){' matching ' + repr(flt) if flt else ''}. ↩ = the settings from before can "
                "be put back · ♻ = in Removed Jobs · 🛡 = firewall rules saved before · 📄 = earlier file kept. "
                f"Log: {ACTIVITY_LOG}")
        except Exception:
            pass

    def _act_filter_ask(self) -> None:
        def handle(v: dict | None) -> None:
            if v is not None:
                self._act_filter = v.get("q", "").strip()
                self._act_refresh()
        self.push_screen(FormModal("🔎 Filter the activity log", [
            {"kind": "input", "id": "q", "label": "Show lines containing (blank = everything):",
             "value": getattr(self, "_act_filter", "")}], "Filter", "primary"), handle)

    def _act_row_menu(self) -> list:
        a = self._table_row("act-table", getattr(self, "_act_rows", []))
        if not a:
            return []
        items = [("🔍 Details", lambda: self._show_text(
            f"🕘 {a.get('what', '')}", time.strftime("%Y-%m-%d %H:%M:%S", time.localtime(a.get("t", 0))) +
            f"\n{a.get('area', '')}: {a.get('what', '')}\n\n" + (a.get("detail") or "(no more detail)") +
            "".join(f"\n\nSaved copy ({l.get('type')}): {l.get('path')}" for l in a.get("links", []))))]
        for l in a.get("links", []):
            typ, path = l.get("type"), l.get("path", "")
            if typ == "trash" and os.path.isdir(path):
                items.append(("↩ Bring it back from Removed Jobs…", lambda p=path: self._act_open_trash(p)))
            elif typ == "fw" and os.path.isdir(path):
                items.append(("🛡 Put the firewall rules back as they were before…",
                              lambda p=path: self._act_fw_restore(p)))
            elif typ == "file" and os.path.isfile(path):
                items.append(("📄 Show the earlier version", lambda p=path: self._show_text(
                    f"📄 {os.path.basename(p)}", Path(p).read_text(errors="replace"))))
            elif typ == "state" and os.path.isfile(path):
                what = {"added": "↩ Undo: take it out again…", "removed": "↩ Undo: put it back (settings)…"}.get(
                    l.get("change"), "↩ Undo: put it back the way it was before…")
                if l.get("change") == "removed" and any(x.get("type") == "trash" for x in a.get("links", [])):
                    continue   # Removed Jobs brings back its files too — offered above
                items.append((what, lambda ln=l, aa=a: self._act_undo(aa, ln)))
        return items

    def _act_open_trash(self, path: str) -> None:
        self._trash_filter = None
        self._switch_to_view("view-trash")

        def pick() -> None:
            self._trash_refresh()
            idx = next((i for i, m in enumerate(getattr(self, "_trash_rows", [])) if m.get("dir") == path), None)
            if idx is not None:
                try:
                    t = self.query_one("#trash-table", DataTable)
                    t.move_cursor(row=idx)
                    t.focus()
                except Exception:
                    pass
            self.set_status("♻ Selected — press ♻ Restore Selected (or Enter) to bring it back.")
        self.call_after_refresh(pick)

    def _act_fw_restore(self, path: str) -> None:
        self._switch_to_view("view-firewall")
        if self._ns_offer("firewall"):
            self.call_after_refresh(lambda: self._fw_restore(pick=path))

    def _undo_sync_change(self, link: dict) -> tuple[bool, list[str]]:
        """↩ Undo for a sync that was edited or removed: (done, what to say). The version that's installed now goes to
        apply_sync_job with it, so root's timer (or yours) of the version taken back doesn't go on running."""
        ident, syncs = link.get("id", ""), self.state.setdefault("syncs", [])
        find = lambda lst: next((j for j in lst if isinstance(j, dict) and _act_ident(_act_clean(j)) == ident), None)  # noqa: E731
        trial = {"syncs": list(syncs)}
        ok, msg = activity_undo_entry(trial, link)
        job, live = find(trial["syncs"]), find(syncs)
        if not ok or job is None:
            return False, ["It wasn't there before that change. Remove it on its own page." if ok else msg]
        if "cron-root" in (job.get("trigger"), (live or {}).get("trigger")) and not self._prime_sudo():
            return False, ["It's run by root (before or after that change), so this needs sudo, and it wasn't given. Nothing was changed."]
        if live is None:      # (it was removed: nothing of it is installed)
            job.pop("script_path", None)      # (as ♻ Deleted does: a two-way sync starts afresh, or files deleted meanwhile were deleted on the other side)
            syncs.append(job)
            try:
                ok2, m2 = apply_sync_job(self.state, job)
            except Exception as e:  # noqa: BLE001
                ok2, m2 = False, f"its files couldn't be written: {e}"
        else:
            was = json.loads(json.dumps(live))
            live.clear()
            live.update(job)
            job = live
            try:
                ok2, m2 = apply_sync_job(self.state, job, was)
            except Exception as e:  # noqa: BLE001 — (a full disk, a setting from an old copy: never left half changed)
                ok2, m2 = False, f"its files couldn't be written: {e}"
            if not ok2:
                try:
                    bad = sync_put_back(self.state, job, was)
                except Exception as e:  # noqa: BLE001
                    bad = f"⚠️ Its script and schedule couldn't be written again: {e}\nOpen it and press Save."
                save_state(self.state)
                return False, [f"It stays the way it is now, because the version from before couldn't be set up: {m2}"] + ([bad] if bad else [])
        okh, mh = install_pre_hook("sync", job) if ok2 else (True, "")
        return True, [msg, f"Its script and trigger were rewritten: {m2}" if ok2 else f"⚠️ {m2}"] + (
            [] if okh else [f"⚠️ Its steps weren't written: {mh}"])

    def _act_undo(self, a: dict, link: dict) -> None:
        key, ident = link.get("key", ""), link.get("id", "")
        name = f"'{ident}'" if ident else f"the '{key.replace('_', ' ')}' setting"
        added = link.get("change") == "added" and bool(ident) and isinstance(self.state.get(key), list)

        def now() -> dict | None:
            return next((j for j in self.state.get(key, []) if isinstance(j, dict) and _act_ident(_act_clean(j)) == ident), None)
        if added and key == "mounts" and now() is not None:
            self._remove_mount(now())     # (its service stays otherwise, and would be listed again at the next start)
            return

        def go() -> None:
            gone = now() if added else None
            sync = gone is None and key == "syncs" and bool(ident)
            if sync:
                try:
                    ok, notes = self._undo_sync_change(link)
                except Exception as e:  # noqa: BLE001
                    ok, notes = False, [f"Rewriting its files failed: {e}\nOpen the sync and press Save."]
                msg = "\n".join(notes)
            elif gone is None:
                ok, msg = activity_undo_entry(self.state, link)
                notes = [msg]
            else:      # (what it runs goes first: a declined sudo or a failure leaves everything as it was)
                ok, msg = activity_undo_entry({key: list(self.state[key])}, link)
                if ok and (key in UNDO_ROOT_KEYS or gone.get("trigger") == "cron-root") and not self._prime_sudo():
                    ok, msg = False, "It's run by root, so taking it away needs sudo, and it wasn't given. Nothing was changed."
                elif ok:
                    try:
                        ok, note = undo_take_down(self.state, key, gone)
                    except Exception as e:  # noqa: BLE001
                        ok, note = False, str(e)
                    notes, msg = [msg, note], msg if ok else f"{name} stays listed, because taking it away didn't work: {note}"
                    if ok:
                        self.state[key] = [j for j in self.state.get(key, []) if j is not gone]
            if not ok:
                self._result("↩ Undo", False, msg)
                return
            save_state(self.state)
            job = now() if ident and not sync and isinstance(self.state.get(key), list) else None
            try:
                if job is not None and key == "restic_jobs":
                    ok2, m2 = self._regenerate_job("restic", job)
                    notes.append("Its script and timer were rewritten." if ok2 else f"⚠️ {m2}")
                elif job is not None and key == "backup_jobs":
                    ok2, m2 = self._regenerate_job(job.get("engine", "borg"), job)
                    notes.append("Its script and timer were rewritten." if ok2 else f"⚠️ {m2}")
                elif job is not None:
                    notes.append("Only the settings were put back — open it on its page and press Save (or "
                                 "Restart) so its service files match.")
            except Exception as e:  # noqa: BLE001
                notes.append(f"⚠️ Rewriting its files failed: {e}")
            log_activity("Undo", f"Undid: {a.get('what', '')}", "\n".join(notes))
            self.refresh_all()
            self._act_refresh()
            self._result("↩ Undo", True, "\n".join(notes))
        self._confirm("↩ Undo this change?",
                      f"{a.get('what', '')}\n\n" + (
                          f"{name} wasn't there before that change, so it's taken away again: its settings, script and timer, "
                          "where it has them (and a config backup's stored passphrase: its archives still need it). What it backed up, copied or took stays." if added else
                          f"This puts {name} back the way it was before that change "
                          f"({time.strftime('%Y-%m-%d %H:%M', time.localtime(a.get('t', 0)))}). Later edits to it are "
                          "replaced. Today's version is logged here too, so you can undo the undo."),
                      "↩ Undo", go, variant="warning")

    def _act_clear(self) -> None:
        def go() -> None:
            try:
                ACTIVITY_LOG.unlink(missing_ok=True)
                for f in ACTIVITY_SNAP_DIR.glob("*.json") if ACTIVITY_SNAP_DIR.is_dir() else []:
                    f.unlink(missing_ok=True)
            except OSError as e:
                self._result("🧹 Clear", False, str(e))
                return
            self._act_refresh()
            self.set_status("🧹 Activity log cleared.")
        self._confirm("🧹 Clear the activity log?",
                      "Forgets the list of changes and the settings copies kept for ↩ Undo. Your jobs, Removed Jobs "
                      "and firewall backups are not touched.", "🧹 Clear", go, variant="warning")

    def _recovery_sheet_make(self) -> None:
        try:
            sec = recovery_sheet(self.state)
            stem = Path.home() / f"backupmanager-recovery-sheet-{time.strftime('%Y-%m-%d')}"
            md, ht = stem.with_suffix(".md"), stem.with_suffix(".html")
            for p, text in ((md, recovery_sheet_markdown(sec)), (ht, recovery_sheet_html(sec))):
                fd = os.open(p, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
                with os.fdopen(fd, "w", encoding="utf-8") as fh:
                    fh.write(text)
        except Exception as e:  # noqa: BLE001
            self._result("🧾 Recovery sheet", False, f"Couldn't write it: {e}")
            return
        log_activity("Recovery", "Disaster-recovery sheet made", str(md), [{"type": "file", "path": str(md)}])
        opened = ""
        if graphical_session() and shutil.which("xdg-open"):
            try:
                subprocess.Popen(["xdg-open", str(ht)], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
                                 start_new_session=True)
                opened = "\nIt's open in your browser — print it from there (Ctrl+P)."
            except OSError:
                pass
        self._result("🧾 Recovery runbook", True,
                     f"Saved:\n  {ht}  (print this one)\n  {md}\n\nThe steps to get everything back on a new "
                     "computer, in order: every repository (all destinations of merged plans), source, password-file "
                     "PATH, remote, SSH host and mount; container stacks and how to load their database dumps; VMs "
                     "and their definitions; your last rehearsals; what a full restore costs and takes — but no "
                     "passwords, keys or tokens."
                     f"{opened}\n\nPrint it and keep it away from this computer; make a new one after big changes.")
        if not opened:
            self._show_text("🧾 Disaster-recovery sheet", recovery_sheet_markdown(sec))

    def _costs_show(self) -> None:
        """⏱ How long getting each backup back takes (no prices: the owner, 2026-12-14)."""
        def show() -> None:
            self.set_status("⏱ Working it out…")

            def w() -> None:
                t = restore_times_text(self.state)
                self.call_from_thread(self.set_status, "")
                self.call_from_thread(self._menu_fns, "⏱ Restore times\n\n" + t, [
                    ("⚙️ My download speed…", settings), ("✅ Done", lambda: None)])
            self.run_worker(w, thread=True, group="costs")

        def settings() -> None:
            def go(v: dict | None) -> None:
                if not v:
                    return
                x = v["mbps"].strip()
                self.state["dl_mbps"] = float(x) if re.match(r"^\d+(\.\d+)?$", x) and float(x) > 0 else 100
                self.state.pop("prices", None)      # (prices typed in before 2026.12.10.248: no longer used)
                save_state(self.state)
                show()
            self.push_screen(FormModal("⏱ Download speed", [
                {"kind": "input", "id": "mbps", "label": "Your download speed (Mbit/s):",
                 "value": str(self.state.get("dl_mbps") or 100)}], "Save", "success"), go)
        show()

    def _space_window(self) -> None:
        """💾 Space at the destinations, your storage limits, and what each backup copies."""
        def w() -> None:
            t = forecast_text(disk_forecast(self.state, remote=True))
            lr = limit_rows(self.state)
            if lr:
                t += "\n\n📐 Your storage limits\n" + limit_text(lr)
            st = src_size_text(self.state)
            if st:
                t += "\n\n📏 What each backup copies\n" + st
            t += ("\n\nSizes are measured daily by the health check (when alerts or a limit are on), or now with 📏 "
                  "Measure Sizes on a job page; a forecast needs a day or more of history. You're warned 3 weeks "
                  "before a destination or a limit is full, and at 90 %.")
            self.call_from_thread(self.set_status, "")
            self.call_from_thread(self._menu_fns, "💾 Space at the destinations\n\n" + t, [
                ("📐 Set a storage limit (Backblaze B2, S3, any cloud)…", self._limit_dialog),
                ("✅ Done", lambda: None)])
        self.set_status("💾 Checking free space (cloud remotes can take a moment)…")
        self.run_worker(w, thread=True, group="forecast")

    def _limit_dialog(self) -> None:
        places = backup_places(self.state)
        if not places:
            self._result("📐 Storage limit", False, "None of your backups goes to cloud storage or another computer — "
                         "a local disk's real free space is used already.")
            return
        lims = self.state.get("dest_limits") or {}
        opts = [(f"{k}  ({', '.join(v)[:50]})" + (f" — limit {size_dec(lims[k])}" if lims.get(k) else ""), k)
                for k, v in sorted(places.items())]

        def fill(key: str) -> str:
            return size_dec(lims[key]) if lims.get(key) else ""

        def go(v: dict | None) -> None:
            if not v:
                return
            key, txt = v["place"], v["limit"].strip()
            new = dict(self.state.get("dest_limits") or {})
            if txt:
                new[key] = parse_size_bytes(txt)
            else:
                new.pop(key, None)
            self.state["dest_limits"] = new
            (self.state.get("limit_alerted") or {}).pop(key, None)    # (a new limit: told afresh)
            save_state(self.state)
            save_measured(self.state, alerted_only=True)
            log_activity("Settings", f"Storage limit for {key}: {size_dec(new[key]) if new.get(key) else 'none'}")
            ok, msg = install_health_timer(self.state)      # (the daily check that measures and warns)
            u = place_usage(self.state, key)
            self._result("📐 Storage limit", ok, (
                f"{key}: limit {size_dec(new[key])} — your backups there measure {size_dec(u['used'])} now."
                if new.get(key) else f"{key}: no limit.") + f"\n\n{msg}" +
                ("\n\nNot measured yet: " + ", ".join(u["unmeasured"]) + " (measured daily, or 📏 now)."
                 if new.get(key) and u["unmeasured"] else ""))

        def validate(v: dict) -> str | None:
            if v["limit"].strip() and not parse_size_bytes(v["limit"]):
                return "Write a size like 2 TB, 500 GB or 1.5 TiB — or leave it empty for no limit."
            return None
        first = opts[0][1]
        self.push_screen(FormModal("📐 Storage limit", [
            {"kind": "note", "value": "Pay-per-use storage (Backblaze B2, S3, Wasabi…) has no size of its own, so "
                                      "nothing can say it's filling up. Set the most you want to store there: the "
                                      "space left is your limit minus what your backups there measure (all of them "
                                      "together). You're warned 3 weeks before it's reached, at 90 % and when it's "
                                      "over — backups keep running. To make the provider itself stop charging more, "
                                      "set its own cap too (Backblaze: Caps & Alerts in its web console)."},
            {"kind": "select", "id": "place", "label": "Where:", "options": opts, "value": first,
             "fill": {k: {"limit": fill(k)} for _l, k in opts}},
            {"kind": "input", "id": "limit", "label": "Limit (e.g. 2 TB, 500 GB — empty = no limit):",
             "value": fill(first)}], "Save", "success", validate), go)

    def _emergency_kit(self) -> None:
        jobs = health_jobs(self.state)
        if not jobs:
            self._result("✉️ Emergency access kit", False, "There are no backups to describe yet.")
            return
        fields = [
            {"kind": "note", "value": "A page for someone you trust — if you can't do it yourself, it tells them how "
                                      "to get your files back from your backups: the program to install, where each "
                                      "copy is, and the commands. Nothing is sent anywhere; you print it or keep it."},
            {"kind": "input", "id": "person", "label": "For (their name):", "value": ""},
            {"kind": "input", "id": "owner", "label": "Your name, as they know you:", "value": ""},
        ] + [{"kind": "checkbox", "id": f"j{i}", "value": True,
              "label": f"{j.get('plan_id') or j['name']}  ({', '.join(br_live_paths(j) if k == 'backrest' else job_sources(j))[:70]})"}
             for i, (k, j) in enumerate(jobs)] + [
            {"kind": "checkbox", "id": "pw", "value": False,
             "label": "Put the repository passwords on the page (a separate, sealed copy — see the warning)"},
            {"kind": "input", "id": "where", "label": "Otherwise: where they'll find the passwords:",
             "value": "in my password manager's emergency access"},
            {"kind": "input", "id": "msg", "label": "A note for them (optional):", "value": ""}]

        def validate(v: dict) -> str | None:
            if not v["person"].strip() or not v["owner"].strip():
                return "Both names, please — the page speaks to them."
            return None

        def write(v: dict) -> None:
            picks = [jobs[i] for i in range(len(jobs)) if v.get(f"j{i}")]
            try:
                page = emergency_kit_html(self.state, picks, v["person"].strip(), v["owner"].strip(), bool(v["pw"]),
                                          v["where"].strip(), v["msg"].strip())
                f = HOME / f"backupmanager-emergency-kit-{re.sub(r'[^A-Za-z0-9]+', '-', v['person'].strip())}.html"
                fd = os.open(f, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
                with os.fdopen(fd, "w", encoding="utf-8") as fh:
                    fh.write(page)
            except Exception as e:  # noqa: BLE001
                self._result("✉️ Emergency access kit", False, f"Couldn't write it: {e}")
                return
            log_activity("Recovery", f"Emergency access kit made for {v['person'].strip()}",
                         "with passwords" if v["pw"] else "without passwords")
            if graphical_session() and shutil.which("xdg-open"):
                with contextlib.suppress(OSError):
                    subprocess.Popen(["xdg-open", str(f)], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
                                     start_new_session=True)
            self._result("✉️ Emergency access kit", True, f"Saved: {f}  (only you can read the file)\n\nPrint it "
                         "(open it in a browser, Ctrl+P), give it to them sealed — and delete the file if it holds "
                         "passwords. Make a new one after big changes.")

        def go(v: dict | None) -> None:
            if not v:
                return
            if v["pw"]:
                if any(k == "backrest" for i, (k, _j) in enumerate(jobs) if v.get(f"j{i}")) and not self._prime_sudo():
                    return
                self._confirm("✉️ A page with your passwords?",
                              "Anyone who holds it can open these backups — everything in them. Print it, seal it, "
                              "keep it somewhere safe (a safe, with your will, with the person), and delete the file "
                              "afterwards. Cloud logins are NOT on it: they'll still need those (or keep them with it).",
                              "Make it", lambda: write(v), variant="error",
                              footer="The file is saved only on this computer, readable only by you.")
            else:
                write(v)
        self.push_screen(FormModal("✉️ Emergency access kit", fields, "Make the page", "success", validate), go)

    def _rec_refresh(self) -> None:
        try:
            self.query_one("#rec-summary", Label).update("⏳ Checking every job…")
        except Exception:
            return
        self._rec_worker()

    @work(thread=True, exclusive=True, group="recovery")
    def _rec_worker(self) -> None:
        rows, repo_dirs = recovery_scorecard(self.state)
        missing = find_unprotected(self.state, [r["path"] for r in rows], repo_dirs)
        ign = set(self.state.get("recovery_ignore", []))
        missing += [m for m in vm_unprotected(self.state) if m["path"] not in ign]
        self.call_from_thread(self._rec_show, rows, missing)

    def _rec_show(self, rows: list[dict], missing: list[dict]) -> None:
        self.rec_rows, self.rec_missing = rows, missing
        self.rec_summary = (sum(r["grade"] == "✅" for r in rows), sum(r["grade"] == "🟡" for r in rows),
                            sum(r["grade"] == "🔴" for r in rows), len(missing))
        try:
            t = self.query_one("#rec-table", DataTable)
            m = self.query_one("#rec-missing", DataTable)
        except Exception:
            return
        t.clear()
        names = {"offsite": "remote", "network": "network share", "other-disk": "other disk", "same-disk": "same disk"}
        for r in rows:
            places = sorted({names[c["place"]] for c in r["copies"]})
            t.add_row(r["grade"], r["path"], f"{r['total']} (3)", f"{r['media']} (2): " + ", ".join(places),
                      "✅" if r["offsite"] else "❌",
                      (fmt_age((time.time() - r["newest"]) / 86400) if r["newest"] else "never") +
                      ("" if r["fresh"] else " ⚠️"),
                      # (the recovery target: a restore drill within 90 days — when did you last PROVE it comes back?)
                      (f"✅ drill {fmt_age((time.time() - r['drilled']) / 86400)}" if r.get("drilled") and
                       r["verified"] == "drill" else
                       f"⚠️ drill {fmt_age((time.time() - r['drilled']) / 86400)}" if r.get("drilled") else
                       "◐ check only — no restore drill" if r["verified"] == "check" else
                       "❌ never" if r.get("versioned", True) else "— a sync can't be drilled"),
                      ", ".join(sorted({f"{c['kind']} {c['name']}" for c in r["copies"]}))[:70])
        if not rows:
            t.add_row("🔴", "Nothing is backed up yet", "", "", "", "", "", "add a backup job, or see the list below")
        m.clear()
        for x in missing:
            note = ""
            if x["partly"]:
                note = "partly: " + ", ".join(x["partly"])[:60]
            if x["holds_backups"]:
                note += (" · " if note else "") + "holds backups — exclude them"
            m.add_row(x["path"], x["why"], note)
        if not missing:
            m.add_row("✅ Nothing obvious is missing", "", "")
        ok, warn, bad, miss = self.rec_summary
        self.query_one("#rec-summary", Label).update(
            f"✅ {ok} fully protected · 🟡 {warn} could be better · 🔴 {bad} at risk · 🔍 {miss} place(s) not backed up")

    def _rec_row_menu(self) -> list:
        r = self._table_row("rec-table", getattr(self, "rec_rows", []))
        if not r:
            return []
        names = {"offsite": "off-site (remote)", "network": "network share", "other-disk": "another disk here",
                 "same-disk": "the same disk"}

        def details() -> None:
            lines = [f"{r['grade']} {r['path']}", "", "Copies:", "  • the original"]
            for c in r["copies"]:
                lines.append(f"  • {c['kind']} '{c['name']}' → {c['dest']}  ({names[c['place']]}"
                             + (", versioned" if c["versioned"] else ", mirror — no history") + ")"
                             + (f", last success {fmt_age((time.time() - c['last']) / 86400)}" if c["last"] else
                                ", never succeeded") + (" — OVERDUE" if c["stale"] else "")
                             + (" — LAST RUN FAILED" if c["failed"] else "")
                             + (f" — as part of {c['via']}" if c.get("via") else ""))
            lines += ["", "To reach 3-2-1:" if r["problems"] else "Meets 3-2-1. 👍"] + \
                [f"  – {p}" for p in r["problems"]]
            if "never proven restorable" in r["problems"]:
                lines.append("    → on one of its backup jobs' pages: 🧪 Restore Drill… — ▶ now, or ⏱ on a schedule (monthly)")
            if "only mirrored (no history)" in r["problems"]:
                lines.append("    → a sync keeps no history and has no restore drill: ➕ Add another backup of it (restic, "
                             "Borg or Kopia keep history, and a drill can prove they come back)")
            if "no off-site copy" in r["problems"]:
                lines.append("    → add a second destination on a remote (🗂️ Destinations… on the job), or a new job")
            if r.get("silenced"):     # (a job of it was told not to remind you: 🔕 on the home page's "why")
                lines += ["", "🔕 Not reminded (you chose that on the home page — click the backup there to change it):"] + \
                    [f"  – {p}" for p in r["silenced"]]
            self._show_text(f"🛟 {r['path']}", "\n".join(lines))
        return [("🔍 What protects it, and what's missing", details),
                ("➕ Add another backup of it…", lambda: self._offer_backup_for([r["path"]], os.path.basename(r["path"])))]

    def _rec_missing_menu(self) -> list:
        x = self._table_row("rec-missing", getattr(self, "rec_missing", []))
        if not x:
            return []
        if x.get("vm"):
            def vm_go() -> None:
                self._switch_to_view("view-vms")
                r = next((v for v in vm_rows(self.state) if v["name"] == x["vm"]), None)
                if r:
                    self._vm_protect(r)
            return [("🛡 Back up this VM…", vm_go), ("🙈 Don't suggest it again", lambda: self._rec_ignore(x["path"]))]
        if x.get("unseen"):       # (not a folder: nothing to back up before it has been looked at)
            return [("🔄 Look again", self._rec_refresh), ("🙈 Don't say this again", lambda: self._rec_ignore(x["path"]))]
        return [("➕ Back it up…", lambda: self._offer_backup_for([x["path"]], os.path.basename(x["path"]) or "data",
                                                                    x["holds_backups"])),
                ("🙈 Don't suggest this folder again", lambda: self._rec_ignore(x["path"]))]

    def _rec_ignore(self, path: str) -> None:
        ign = self.state.setdefault("recovery_ignore", [])
        if path not in ign:
            ign.append(path)
        save_state(self.state)
        self._rec_refresh()

    def _offer_backup_for(self, paths: list[str], label: str, exclude: list[str] | None = None) -> None:
        """Add folders to an existing backup job, or start a new one prefilled with them."""
        jobs = [(f"🛡 restic · {j['name']} → {j.get('repo', '')}", f"restic:{j['name']}")
                for j in self.state.get("restic_jobs", [])] + \
               [(f"🛡 {j.get('engine', 'borg')} · {j['name']} → {j.get('repo', '')}", f"{j.get('engine', 'borg')}:{j['name']}")
                for j in self.state.get("backup_jobs", [])]
        opts = jobs + [("🆕 A new Restic job (encrypted, versioned — recommended)", "new:restic"),
                       ("🆕 A new Borg job", "new:borg"), ("🆕 A new Kopia job", "new:kopia"),
                       ("🆕 A new Tar archive job", "new:tar")]
        fields = [{"kind": "note", "value": "Back up: " + ", ".join(paths)},
                  {"kind": "select", "id": "to", "label": "Into:", "options": opts, "value": opts[0][1]}]
        if exclude:
            fields.append({"kind": "note", "value": "[yellow]⚠️ It holds backups (" + ", ".join(exclude) +
                                                    ") — add them to the job's excludes so backups don't back up "
                                                    "backups.[/yellow]"})

        def go(v: dict | None) -> None:
            if not v:
                return
            kind, name = v["to"].split(":", 1)
            slug = sanitize_slug(label) or "data"
            if kind == "new":
                pf = {"name": slug, "source": paths[0], "sources": paths}
                if name == "restic":
                    self.push_screen(ResticJobModal(prefill={**pf, "_new": True, "pre_steps": [],
                                                             "excludes": excl_text(exclude or [])},
                                                    notice="Prefilled — pick where it goes and Save."),
                                     lambda r: r and self._save_restic_entry(r))
                else:
                    self._open_backup_job_modal(name, prefill=pf, notice="Prefilled — pick where it goes and Save.")
                return
            lst = self.state.get("restic_jobs", []) if kind == "restic" else self.state.get("backup_jobs", [])
            job = next((j for j in lst if j["name"] == name and (kind == "restic" or j.get("engine", "borg") == kind)),
                       None)
            if not job:
                return
            old = job_sources(job)
            kept = [x for x in old if not any(_inside(_norm(x), _norm(p)) for p in paths)]
            new = kept + [p for p in paths if p not in kept]
            pf = dict(job, sources=new, source=new[0])
            note = f"Added {', '.join(paths)} — check and Save."
            if kind == "restic":
                self.push_screen(ResticJobModal(existing=job, prefill=pf, notice=note),
                                 lambda r: r and self._save_restic_entry(r))
            else:
                self._open_backup_job_modal(kind, existing=job, prefill=pf, notice=note)
        self.push_screen(FormModal("➕ Back it up", fields, "Open Editor ›", "primary"), go)

    # ----- ♻ deleted jobs -----
    def _trash_settings_sync(self) -> None:
        _TRASH_STATE["trash_enabled"] = self.state.get("trash_enabled", True)

    def _trash_startup(self) -> None:
        self._trash_settings_sync()
        keep = trash_keep_setting(self.state)

        def work() -> None:
            trash_purge(keep)
            if TRASH_DIR.is_dir() and keep != "0" and not (SYSTEMD_USER_DIR / f"{TRASH_TIMER}.timer").exists():
                trash_install_timer(keep)
        threading.Thread(target=work, daemon=True).start()
        self.set_interval(6 * 3600, lambda: threading.Thread(target=trash_purge, args=(trash_keep_setting(
            self.state),), daemon=True).start())

    def _trash_open(self, kinds: set | None) -> None:
        self._trash_filter = kinds
        self._switch_to_view("view-trash")

    def _trash_refresh(self) -> None:
        try:
            t = self.query_one("#trash-table", DataTable)
        except Exception:
            return
        kinds = getattr(self, "_trash_filter", None)
        items = [m for m in trash_items() if not kinds or m["kind"] in kinds]
        self._trash_rows = items
        t.clear()
        for m in items:
            what = TRASH_KINDS.get(m["kind"], ("", m["kind"]))[1]
            if m["kind"] == "sync" and (m.get("entry") or {}).get("tool") == "rsync":
                what = "rsync job"
            t.add_row(time.strftime("%Y-%m-%d %H:%M", time.localtime(m.get("when", 0))), what,
                      m.get("label", "")[:90], str(len(m.get("files", []))) + " + settings")
        keep = trash_keep_setting(self.state)
        on = self.state.get("trash_enabled", True)
        what = ", ".join(TRASH_KINDS[k][1] + "s" for k in sorted(kinds)) if kinds else "everything"
        self.query_one("#trash-summary", Label).update(
            f"Showing: {what} — {len(items)} item(s). " + (
                "[bold]Keeping copies is turned off[/bold] (⚙ Settings)." if not on else
                f"Copies are kept until the computer restarts, in {TRASH_DIR}." if keep == "N" else
                f"Copies are kept until you delete them, in {TRASH_DIR}." if keep == "0" else
                f"Copies are kept {keep} days, in {TRASH_DIR}.")
            + ("" if not kinds else "  👁 Show All Kinds lists the rest."))

    def _trash_selected(self) -> dict | None:
        rows = getattr(self, "_trash_rows", [])
        try:
            r = self.query_one("#trash-table", DataTable).cursor_row
        except Exception:
            return None
        if r is None or not (0 <= r < len(rows)):
            self.set_status("Pick a deleted item first.")
            return None
        return rows[r]

    def _handle_trash_button(self, bid: str) -> bool:
        if bid.startswith("btn-trash-open-"):
            k = bid[len("btn-trash-open-"):]
            self._trash_open({"snapshot"} if k.startswith("snapshot") else {"sync"} if k == "rsync" else {k})
            return True
        if not bid.startswith("btn-trash-"):
            return False
        if bid == "btn-trash-files":
            self._switch_to_view("view-files")
            return True
        if bid == "btn-trash-all":
            self._trash_filter = None
            self._trash_refresh()
        elif bid == "btn-trash-settings":
            def validate(v: dict) -> str | None:
                k = v["keep"].strip().upper()
                return None if k == "N" or (k.isdecimal() and int(k) <= 3650) else \
                    "Type a number of days (1–3650), 0 to keep them until you delete them, or N."

            def save(v: dict | None) -> None:
                if v is None:
                    return
                keep = v["keep"].strip().upper()
                self.state["trash_enabled"] = bool(v["on"])
                self.state["trash_keep"] = keep
                self.state.pop("trash_days", None)
                save_state(self.state)
                self._trash_settings_sync()
                gone = trash_purge(keep, asked=True)
                ok, msg = trash_install_timer(keep)
                self._trash_refresh()
                self._result("⚙ Deleted-job copies", ok, msg + (f"\nCleared {gone} copy/copies that are now past "
                                                                "the limit." if gone else ""))
            self.push_screen(FormModal("⚙ Deleted-job copies", [
                {"kind": "checkbox", "id": "on", "value": self.state.get("trash_enabled", True),
                 "label": "Keep a copy of every mount / job / schedule I remove (recommended)"},
                {"kind": "input", "id": "keep", "label": "How long to keep them:",
                 "value": trash_keep_setting(self.state)},
                {"kind": "note", "value": "  [bold]30[/bold] (any number) = that many days   ·   [bold]0[/bold] = until "
                                          "I delete them   ·   [bold]N[/bold] = until the computer restarts"},
                {"kind": "note", "value": "[dim]The same setting applies to the earlier versions the Docker / Podman "
                                          "compose editor keeps (🕘 Earlier Versions; at most 15 per file either way).[/dim]"},
                {"kind": "note", "value": f"[dim]A small user timer ({TRASH_TIMER}.timer) does the clearing daily and "
                                          f"after each start-up, even when backupmanager isn't open. Copies live in "
                                          f"{TRASH_DIR} (only your user can read it). Copies of Backrest plans "
                                          "include their repository password.[/dim]"}], "Save", "primary", validate),
                save)
        else:
            m = self._trash_selected()
            if not m:
                return True
            if bid == "btn-trash-show":
                ent = json.dumps(shown_without_secrets(m.get("entry")), indent=2, default=str)   # (no keys or logins)
                files = "\n".join(f"  {'🔒 ' if f.get('root') else ''}{f['path']}" for f in m.get("files", []))
                units = "\n".join(f"  {u['name']} ({u['scope']}, {'enabled' if u.get('enabled') else 'not enabled'})"
                                  for u in m.get("units", []))
                self._show_text(f"♻ {m.get('label', '')}", f"Files kept in this copy (🔒 = root's: never copied "
                                f"back — written again from its settings):\n{files or '  (none)'}\n\n"
                                f"Timers / services:\n{units or '  (none)'}\n\nSettings:\n{ent}")
            elif bid == "btn-trash-delete":
                def gone() -> None:
                    shutil.rmtree(m["dir"], ignore_errors=True)
                    self._trash_refresh()
                self._confirm("Delete this copy for good?", f"{m.get('label', '')}\n\nIt can't be restored "
                              "afterwards.", "Delete", gone)
            elif bid == "btn-trash-restore":
                rebuilt = m["kind"] in ("br", "snapshot")   # (root's files written again from its settings)
                need_root = rebuilt or (m["kind"] == "sync" and (m.get("entry") or {}).get("trigger") == "cron-root")

                def go() -> None:
                    if need_root and not self._prime_sudo():
                        self._result("♻ Restore", False, "This needs sudo (it puts back root-owned files).")
                        return
                    # (an rclone setting root may not use yet: asked here, the deleted job is in no list the Doctor goes through)
                    self._root_rclone_first([("backrest" if m["kind"] == "br" else m["kind"], m["entry"])] if need_root else [], places, lambda: self._result(
                        "♻ Restore", False, "Not restored: root may not use that rclone setting. The deleted copy stays here."))

                def places() -> None:
                    if m["kind"] == "br":   # (root has no record of its folders any more: you look first, as on saving)
                        seen = copy.deepcopy(m["entry"])
                        seen.pop("_places_ok", None)
                        self._br_ask_places([seen], lambda: restore(bool(seen.get("_places_ok"))))
                        return
                    restore()

                def restore(places_ok: bool = False) -> None:
                    ok, notes = trash_restore(m, self.state, places_ok)
                    self.refresh_all()
                    self._trash_refresh()
                    self._result("♻ " + TRASH_KINDS[m["kind"]][1] + (" restored" if ok else " — not restored"), ok,
                                 "\n".join(notes) + ("\n\nIt's back on its page." if ok else ""))
                files = "\n".join(f"  • {f['path']}" for f in m.get("files", []) if not f.get("root"))
                rooted = any(f.get("root") for f in m.get("files", []))
                root_txt = ("Root's files are written again from its settings (never copied back from the deleted "
                            "copy), and its timer is started.\n" if rebuilt else
                            "It ran as a system service, which isn't put back from a deleted copy — set it up "
                            "again on the Mounts page.\n" if m["kind"] == "mount" and rooted else
                            "Files that need root aren't put back by this tool — you'll get the command to copy "
                            "them yourself.\n" if rooted else "")
                self._confirm(f"♻ Restore this {TRASH_KINDS[m['kind']][1]}?",
                              f"{m.get('label', '')}\n\n" + (f"Puts back:\n{files}\n" if files else "") +
                              root_txt +
                              ("Your own timers / services that were on are switched on again."
                               if any(u.get("scope") == "user" for u in m.get("units", [])) else "")
                              + ("\n(Needs sudo.)" if need_root else ""), "Restore", go, "success")
        return True

    def _lab_leftovers_remove(self) -> None:
        """🧹 What the retired practice lab left: its own remove script (VMs, disks, snapshots, network) — typed. Its
        folder is never deleted for you (a folder you chose): listed, with the command."""
        def work_() -> None:
            lo = lab_leftovers(self.state)
            self.call_from_thread(show, lo)

        def show(lo: dict) -> None:
            text = lab_leftovers_text(lo)
            if not (lo["vms"] or lo["net"]):
                self.state.pop("lab", None)
                save_state(self.state)
                self._show_text("🧹 Practice lab", text + "\n\n(Its VMs and network are already gone.)"
                                if lo["dir"] else "Nothing of the practice lab is left on this computer.")
                return
            if lo["down"]:
                steps = [["bash", "-c", f"cd {shlex.quote(lo['dir'])} && ./lab-down.sh --all"]]
            else:
                v = ["virsh", "-c", "qemu:///system"]
                steps = [[*v, "destroy", n] for n in lo["vms"]] + \
                    [[*v, "undefine", n, "--remove-all-storage", "--snapshots-metadata", "--nvram"] for n in lo["vms"]] + \
                    ([[*v, "net-destroy", "bmlab"], [*v, "net-undefine", "bmlab"]] if lo["net"] else [])

            def go() -> None:
                self._run_terminal_steps(steps, "🧹 Removing what the practice lab left (its VMs, their disks, its network)")
                if not (lab_leftovers(self.state)["vms"] or lab_leftovers(self.state)["net"]):
                    self.state.pop("lab", None)
                    save_state(self.state)
                    log_activity("Retired", "Practice lab: its VMs and network removed")
                self._doctor_refresh_safe()
            self._confirm("🧹 Remove the practice lab's VMs?", text + "\n\nDeletes those VMs, their disks and snapshots, "
                          "and the lab's network. Nothing else on this computer; your folder stays (listed above).",
                          "🧹 Remove them", go, variant="error")
        self.run_worker(work_, thread=True, group="lab-leftovers", exclusive=True)
