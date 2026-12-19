    # ----- page actions -----
    def _br_edit(self, job: dict) -> None:
        r = job.get("retention", {})
        fields = [
            {"kind": "note", "value": f"[bold]{job['plan_id']}[/bold] → {_no_login(job['uri'])}"},
            {"kind": "select", "id": "sched-preset", "label": "Schedule Preset:", "value": "CUSTOM",
             "options": SCHEDULE_PRESETS},
            {"kind": "input", "id": "sched-custom", "label": "Systemd OnCalendar (manual = no timer):",
             "value": job.get("schedule") or "manual"},
            {"kind": "checkbox", "id": "timer_on", "value": bool(job.get("timer_enabled", True)),
             "label": "▶ Run on this schedule (timer on) — untick to run it only by hand for now"},
            *[{"kind": "input", "id": k, "label": f"{k.replace('-', ' ').capitalize()} (0 = not used):",
               "value": str(r.get(k, 0))} for k in ("keep-last", "keep-hourly", "keep-daily", "keep-weekly",
                                                     "keep-monthly", "keep-yearly")],
            {"kind": "note", "value": "[dim]All zero = keep everything.[/dim]"},
            {"kind": "textarea", "id": "maps", "label": "Folder mappings (host:snapshot path), one per line:",
             "value": "\n".join(f"{m['host']}:{m['snap']}" for m in job.get("maps", []))},
            {"kind": "textarea", "id": "added", "label": "➕ Added folders — real folders on this computer, one per line, "
             "backed up to every destination (the plan's own folders above stay as they are; the next run reads only "
             "the new ones):", "value": "\n".join(job.get("added_paths") or [])},
            {"kind": "textarea", "id": "excludes", "label": "Leave out — one name or pattern per line (a comma is part of it):",
             "value": "\n".join(job.get("excludes") or [])},
            *alert_fields(self.state, job, "this plan"),
            {"kind": "checkbox", "id": "prune", "value": job.get("prune_weekly", True), "label": "Prune once a week (with the first run after 7 days)"},
            {"kind": "checkbox", "id": "auto_unlock", "value": bool((job.get("limits") or {}).get("auto_unlock")),
             "label": "🔓 Always remove stale locks before each backup and prune — on every destination"},
        ]
        # (on its own but switched off — split off by an older version while it was: the tick is the only way back on)
        pick_dests = len(br_dests(job)) > 1 or bool(job.get("disabled"))
        if pick_dests:
            fields.append({"kind": "note", "value": "[bold]Destinations[/bold] — untick one to stop backing up there for "
                                                    "now (its backups and settings stay). ✂️ Split (Enter on the plan) "
                                                    "makes one its own plan again."})
            fields += [{"kind": "checkbox", "id": f"dest{i}", "value": not d.get("disabled"),
                        "label": f"{i + 1}. {_no_login(d['uri'])}   ({d['plan_id']})"} for i, d in enumerate(br_dests(job))]
        # 📸 — next to the pre-backup steps: a pause step is added right below
        live_paths = list(dict.fromkeys(p for d in br_dests(job) for p in br_live_paths(d)))
        pools = snapview_pools(live_paths) if shutil.which("zfs") else []
        fields.append({"kind": "note", "value": "[bold]📸 Back up from a snapshot[/bold] (ZFS) — every file from one "
                                                "moment; the snapshot is removed afterwards. If one can't be taken, the "
                                                "live files are backed up and the alert says why."})
        fields.append({"kind": "checkbox", "id": "snap_view", "value": bool(job.get("snap_view")),
                       "label": "📸 Back up from a snapshot"})
        if len(pools) > 1:
            fields.append({"kind": "note", "value": f"Its folders are on {len(pools)} pools ({', '.join(pools)}), "
                                                    "snapshotted one right after the other. If one app writes to both "
                                                    "(a database on one, its files on the other), pause it while they're "
                                                    "taken: [bold]🗄️ Pre-backup Steps[/bold] (just below) › ⏸ Pause "
                                                    "containers while it runs › tick the app's containers › ⏸ Pause "
                                                    "them. It's paused for a second or two, then runs again."})
            fields.append({"kind": "checkbox", "id": "snap_no_pause_tip", "value": bool(job.get("snap_no_pause_tip")),
                           "label": "I'm sure no app writes to both, so don't remind me"})
        draft = {"pre_steps": [dict(x) for x in job.get("pre_steps") or []], "pre_strict": bool(job.get("pre_strict"))}
        fields.append(self._presteps_field("backrest", draft, lambda m: {
            **job, "maps": [{"host": x["host"], "snap": x["container"]} for x in parse_mappings(m.collect()["maps"])[0]]}))

        adv = {k: job[k] for k in adv_keys(job, "backrest") if k in job}
        fields.append(self._adv_field("backrest", adv))

        def validate(v: dict) -> str | None:
            why = oncalendar_problem(v.get("sched-custom") or "")
            if why:
                return why
            if pick_dests and not any(v.get(f"dest{i}") for i in range(len(br_dests(job)))):
                return "Keep at least one destination switched on (or turn the plan's timer off instead)."
            for k in ("keep-last", "keep-hourly", "keep-daily", "keep-weekly", "keep-monthly", "keep-yearly"):
                if not (v.get(k) or "0").isdecimal():
                    return "Retention values must be whole numbers."
            maps, err = parse_mappings(v["maps"])
            if err:
                return err
            bad = br_added_problem(job, [x.strip() for x in v.get("added", "").splitlines() if x.strip()],
                                   [m["container"] for m in maps])
            if bad:
                return bad
            for m in maps:
                if m["host"].rstrip("/") not in [x["host"].rstrip("/") for x in job.get("maps") or []] and \
                        not os.path.isdir(m["host"]) and os.path.exists(m["host"]):
                    return f"{m['host']} is a file: map the folder it's in."
                g = path_guard(m["container"])
                if g and m["container"] not in ("/mnt", "/srv", "/media", "/opt"):
                    return f"{m['container']}: {g}."
            if v.get("snap_view") and not job.get("snap_view"):
                live = list(dict.fromkeys(p for d in br_dests(job) for p in br_live_paths(
                    {**d, "maps": [{"host": x["host"], "snap": x["container"]} for x in maps]} if d is job else d)))
                why = snapview_problem(live, [d.get("uri", "") for d in br_dests(job)])
                if why:
                    return f"📸 Not from a snapshot: {why}."
            return None

        def go(v: dict | None) -> None:
            if not v or not self._prime_sudo():
                return
            # (worked out on a copy: cancelled, or refused by root, nothing has changed — the plan used to keep the edit
            # while root's script was the old one)
            new = copy.deepcopy(job)
            sched = v["sched-custom"].strip()
            new["schedule"] = "" if sched.lower() in ("", "manual") else sched
            new["timer_enabled"] = bool(v.get("timer_on", True))
            new["retention"] = {k: int(v[k]) for k in ("keep-last", "keep-hourly", "keep-daily", "keep-weekly",
                                                       "keep-monthly", "keep-yearly") if int(v.get(k) or 0)}
            maps, _ = parse_mappings(v["maps"])
            new["maps"] = [{"host": m["host"], "snap": m["container"]} for m in maps]
            new["excludes"] = [e.strip() for e in v["excludes"].splitlines() if e.strip()]
            br_set_added(new, [x.strip() for x in v.get("added", "").splitlines() if x.strip()])
            apply_alert_values(new, v)
            new["prune_weekly"] = bool(v["prune"])
            was_snap = bool(new.get("snap_view"))
            new["snap_view"] = bool(v.get("snap_view"))
            if "snap_no_pause_tip" in v:
                new["snap_no_pause_tip"] = bool(v.get("snap_no_pause_tip"))
            if pick_dests:
                for i, d in enumerate(br_dests(new)):
                    d["disabled"] = not v.get(f"dest{i}")
            new.update(adv)
            new["pre_steps"], new["pre_strict"] = draft["pre_steps"], draft["pre_strict"]
            lim = new.setdefault("limits", {})
            unlock = bool(lim.get("auto_unlock")) != bool(v.get("auto_unlock"))
            lim["auto_unlock"] = bool(v.get("auto_unlock"))

            def put_in() -> tuple[bool, str]:
                if root_rclone_new([("backrest", new)]):
                    self._root_rclone_first([("backrest", new)], put_in)
                    return False, "waiting for your answer about what root may use"
                cmds = root_commands_new("backrest", new)
                if cmds:
                    self._root_commands_ask([("backrest", new, cmds)], put_in)
                    return False, "waiting for your answer about what root runs"
                ok, msg = install_br_job(new, None)
                if not ok:
                    self.set_status(f"❌ {msg} — nothing was changed")
                    return ok, msg
                more = [install_limits("backrest", new)] if unlock else []
                more.append(install_pre_hook("backrest", new))
                if (new.get("check") or {}).get("enabled"):      # (or a destination switched on now was never checked)
                    more.append(install_check("backrest", new, self.state)[:2])
                if new["timer_enabled"]:
                    br_runs_again(new, self.state)
                job.clear()
                job.update(new)
                save_state(self.state)
                self.refresh_backrest_page()
                bad = [m for good, m in more if not good]
                self.set_status(f"⚠️ {msg} But not everything went through: {'; '.join(bad)}" if bad else f"✅ {msg}")
                return ok, msg
            changed = br_place_changes(new)
            if changed:   # (a folder now leads elsewhere than when last saved: you look first, typed)
                def go_on() -> None:
                    new["_places_ok"] = True
                    put_in()
                self._confirm("⚠️ Folders lead somewhere else now", "Since this plan was last saved, these folders lead "
                              "to a different place:\n  " + "\n  ".join(changed) + "\n\nIf you moved them, that's "
                              "expected: confirm, and root backs up the new place from now on. If you didn't, something "
                              "running as you may have swapped a folder for a link (to /root or /etc, say) — cancel and "
                              "look first (your changes to the plan aren't saved then).", "They're mine, back up the new place",
                              go_on, "error")
                return
            ok, msg = put_in()
            if ok and job.get("snap_view") and not was_snap:   # (said once, when 📸 is switched on — the Doctor keeps it)
                live = list(dict.fromkeys(p for d in br_dests(job) for p in br_live_paths(d)))
                _z, rest = snapview_split(live)
                tip = "\n\n".join(x for x in (
                    (f"From a snapshot: {', '.join(_z)}. Not on ZFS, so read live as before: {', '.join(rest)}."
                     if rest else ""), snapview_pause_tip(job, live)) if x)
                if tip:
                    self._result("📸 One more thing", True, tip)

        self.push_screen(FormModal(f"✏️ Edit '{job['plan_id']}'", fields, "Save", "success", validate), go)

    @work(group="br-run")
    async def _br_run_progress(self, job: dict, title: str, args: list[str]) -> None:
        """Run the root job script with the in-app progress window (restic progress lines, live log)."""
        script = str(ROOT_LIB_DIR / f"{br_unit_base(job)}.sh")
        self.set_status(f"{title}…")
        rc, out = await self._run_backup_with_progress(
            title, ["sudo", "-n", "env", "RESTIC_PROGRESS_FPS=0.5", "BM_MANUAL=1", "BM_UNLOCK=1", script, *args],
            dict(os.environ), BR_LOG_DIR,
            br_unit_base(job), True, job_key=f"br:{job['name']}" if not args else "", repair_key=f"br:{job['name']}")
        self.refresh_backrest_page()
        if self._left_alone(out, title):
            return
        self.set_status(f"✅ {title} — done." if rc in (0, 3) else f"❌ {title} — failed (exit {rc}); see the window / log.")

    def _br_ask_places(self, jobs: list[dict], go) -> None:
        """Before root installs plans it has no record of (imported, split off, brought back): where a folder leads into
        the system's own places — Docker's volumes, say — you look first, typed; then go(). Without this they were
        refused with "open the plan and save it", and a plan that isn't there yet can't be opened. Needs cached sudo."""
        ask = [(j, br_place_changes(j)) for j in jobs]
        ask = [(j, ch) for j, ch in ask if ch]
        if not ask:
            go()
            return

        def yes() -> None:
            for j, _ch in ask:
                j["_places_ok"] = True
            go()
        self._confirm("⚠️ Look at these folders first", "Root is going to back up these folders:\n" + "\n".join(
            f"  {j.get('plan_id') or j['name']} — {c}" for j, ch in ask for c in ch) + "\n\nFor a container's data "
            "(/var/lib/docker/…) that's expected: confirm. If a folder of yours leads somewhere you don't expect, "
            "something may have swapped it for a link — cancel and look first (nothing is changed then).",
            "They're right, back them up", yes, "error")

    def _br_real_paths(self, job: dict) -> None:
        """Back up the real folders instead of showing them at Backrest's container paths. Nothing is uploaded
        again (restic stores content, not paths); older snapshots stay and still restore to the right place."""
        name = job.get("plan_id") or job["name"]
        if job.get("real_paths"):
            self._br_real_paths_back(job)
            return
        maps = job.get("maps", [])
        # (every destination's: they all switch)
        pairs = list(dict.fromkeys((p, tuple(br_expand(p, d.get("maps") or [], d.get("excludes"))))
                                   for d in br_dests(job) for p in d.get("paths") or []))
        missing = [p for p, r in pairs if not r]
        if missing:
            self._result("🔁 Real paths", False, "These plan folders aren't on — and don't contain — any folder "
                         "mapped into the Backrest container, so there's no real path to switch to:\n  " +
                         "\n  ".join(missing) + "\n\nAdd the mapping with ✏️ Edit… (container folder → folder on "
                         "this computer), then try again.")
            return
        if not self._prime_sudo():
            return
        there = {r: folder_or_file(r) for _p, rs in pairs for r in rs}
        files = [r for r, what in there.items() if what == "file"]
        if files:      # (root's layer is put over folders: the plan stopped at every run, its other folders too)
            self._result("🔁 Real paths", False, "These are single files, and with real paths root only backs up folders:\n  " +
                         "\n  ".join(files) + "\n\nThe plan stays as it is, and goes on backing them up.")
            return
        gone = [r for r, what in there.items() if not what]
        if gone:
            self._result("🔁 Real paths", False, "These folders don't exist on this computer, so the backup would "
                         "fail:\n  " + "\n  ".join(gone) + "\n\nFix the mapping (✏️ Edit…) or create them first.")
            return

        def real_name(r: str) -> str:
            return r if br_given(r) == r else f"{br_given(r)} ({r} is a link to it)"
        body = ("New snapshots will hold the folders under their real names:\n" +
                "\n".join(f"  {p}  →  {', '.join(real_name(r) for r in rs)}" for p, rs in pairs) +
                ("\n  (a folder made of several mounted folders becomes those folders — everything that was "
                 "in it is still backed up)" if any(len(rs) > 1 or (maps and br_real_path(p, maps) is None)
                                                  for p, rs in pairs) else "") +
                "\n\n• Nothing is uploaded again — restic keeps files by content, and all of it is already in the "
                "repository. But the first run reads and checks every file once (there's no earlier snapshot "
                "with these paths to compare with), so it takes about as long as reading the folders from disk."
                "\n• Older snapshots stay exactly as they are and still restore to the right folders."
                "\n• Retention keeps treating old and new snapshots as one history (same host and tag)."
                "\n• Backrest itself can't continue this plan afterwards — if it still runs it, turn that plan off "
                "there, or it keeps adding snapshots under the old paths.")

        def go() -> None:
            new = copy.deepcopy(job)
            for d in br_dests(new):     # a merged plan: every destination switches
                d["real_paths"] = True
            self._br_ask_places([new], lambda: switch(new))

        def switch(new: dict) -> None:
            prev = json.loads(json.dumps(job))
            job.clear()
            job.update(new)
            ok, msg = install_br_job(job, None)
            if not ok:
                left = br_put_back(job, prev)
                self._result("🔁 Real paths", False, f"Couldn't update the plan{'' if left else ' (nothing changed)'}: {msg}" +
                             (f"\n\n{left}" if left else ""))
                return
            save_state(self.state)
            self.refresh_all()

            def run() -> None:
                self._br_run_progress(job, f"💾 First backup of {name} with real paths (reads every file once)", [])
            self._menu_fns(f"🔁 '{name}' now backs up the real folders.", [
                ("▶ Run the first backup now (recommended — the slow one, while you're watching)", run),
                ("⏰ Let the timer do it at its next run", lambda: None)])
        self._confirm(f"🔁 Switch '{name}' to the real paths?", body, "🔁 Switch", go, variant="warning")

    def _br_real_paths_back(self, job: dict) -> None:
        """It reads the real folders: say which, and offer the plan's own paths again."""
        name = job.get("plan_id") or job["name"]
        now = f"'{name}' already backs up the real folders:\n  " + "\n  ".join(br_live_paths(job))
        if job.get("added_paths"):
            self._result("🔁 Real paths", True, now + "\n\nBack to the plan's own paths? Take its ➕ added folders out first (✏️ Edit).")
            return

        def back() -> None:
            if not self._prime_sudo():
                return
            prev = json.loads(json.dumps(job))
            for d in br_dests(job):
                d.pop("real_paths", None)
            ok, msg = install_br_job(job, None)
            if not ok:
                left = br_put_back(job, prev)
                self._result("🔁 Real paths", False, f"Couldn't update the plan{'' if left else ' (nothing changed)'}: {msg}" +
                             (f"\n\n{left}" if left else ""))
                return
            save_state(self.state)
            self.refresh_all()
            self._result("🔁 Real paths", True, f"'{name}' uses its own paths again, as Backrest did. Its next run reads every file once; nothing "
                         "is uploaded again, and every snapshot stays.")
        self._menu_fns(now, [("Leave it like this (recommended)", lambda: None), ("↩ Back to the plan's own paths…", lambda: self._confirm(
            f"Back to '{name}'s own paths?", "New snapshots hold its folders under the names Backrest used:\n  " +
            "\n  ".join(dict.fromkeys(p for d in br_dests(job) for p in d.get("paths") or [])) +
            "\n\nNothing is uploaded again, and snapshots made since the switch stay.", "↩ Go back", back, variant="warning"))])

    def _handle_backrest_button(self, bid: str, forced: dict | None = None) -> bool:
        if not bid.startswith("btn-br-"):
            return False
        if bid in ("btn-br-import", "btn-br-file"):   # (the importer is an add-on; plans here run without it)
            if self._ns_offer("backrestimport"):
                self._br_import() if bid == "btn-br-import" else self._br_import_file()
            return True
        if bid == "btn-br-refresh":
            self.refresh_backrest_page()
            return True
        job = forced or self._br_selected()
        if not job:
            return True
        base = br_unit_base(job)
        script = str(ROOT_LIB_DIR / f"{base}.sh")
        if bid in ("btn-br-run", "btn-br-dry", "btn-br-prune"):
            if not self._prime_sudo():
                return True
            arg = {"btn-br-run": [], "btn-br-dry": ["--dry-run"], "btn-br-prune": ["--prune"]}[bid]
            title = {"btn-br-run": f"💾 Backing up {job['plan_id']}", "btn-br-dry": f"🧪 Dry run of {job['plan_id']}",
                     "btn-br-prune": f"🧹 Pruning the repository of {job['plan_id']}"}[bid]
            self._br_run_progress(job, title, arg)
        elif bid in ("btn-br-snaps", "btn-br-restore"):
            self._br_pick_dest(job, f"📜 {job['plan_id']}: the snapshots of which destination?",
                               self._open_snapshot_browser)
        elif bid == "btn-br-snaps-text":
            if not self._prime_sudo():
                return True
            self.set_status(f"📜 Reading the snapshots of {job['plan_id']}…")

            def work_() -> None:
                rc, out = _run_quiet(["sudo", "-n", script, "--snapshots"], timeout=600)
                self.call_from_thread(self._show_text, f"📜 Snapshots — {job['plan_id']}",
                                      out.strip() or f"restic exited {rc} with no output.")
                self.call_from_thread(self.set_status, "" if rc == 0 else "⚠️ Couldn't list the snapshots.")

            self.run_worker(work_, thread=True, group="backrest")
        elif bid == "btn-br-retprev":
            self._retention_preview("backrest", job)
        elif bid == "btn-br-limits":
            self._limits_dialog("backrest", job)
        elif bid == "btn-br-drill":
            self._drill_dialog("backrest", job)
        elif bid == "btn-br-unlock":
            self._unlock_dialog("backrest", job)
        elif bid == "btn-br-repair":
            self._repair_dialog("backrest", job)
        elif bid == "btn-br-userconf":
            self._br_use_user_conf(job)
        elif bid == "btn-br-realpaths":
            self._br_real_paths(job)
        elif bid == "btn-br-convert":
            if self._ns_offer("backrestimport"):   # (the Backrest importer add-on does the converting)
                self._br_convert(job)
        elif bid == "btn-br-presteps":
            self._presteps_dialog("backrest", job)
        elif bid == "btn-br-check":
            self._check_dialog("backrest", job)
        elif bid == "btn-br-key":
            places = []
            for d in br_dests(job):     # a merged plan: every destination
                ctx = self._restic_ctx_for_br(d)
                # the real address (with its login) and the keys go to restic through its environment, not argv
                places.append({"label": _no_login(d["uri"]), "repo": d["uri"], "pass_file": ctx["pass_file"],
                               "sudo": True, "env": ctx["env"], "flags": ctx["flags"], "br_job": d})
            self._restic_key_dialog(f"migrated plan '{job['plan_id']}'", places)
        elif bid == "btn-br-edit":
            self._br_edit(job)
        elif bid == "btn-br-timer":
            if not job.get("schedule"):
                self.set_status("This plan has no schedule — ✏️ Edit to set one.")
                return True
            if not self._prime_sudo():
                return True
            on = run_systemctl_system_active(f"{base}.timer")
            rc, out = _run_quiet(["sudo", "-n", "systemctl", "disable" if on else "enable", "--now", f"{base}.timer"],
                                 timeout=30)
            if rc == 0:   # (saved only when systemd did it — the setting never says the opposite of what runs)
                job["timer_enabled"] = not on
                if not on:
                    br_runs_again(job, self.state)
                save_state(self.state)
            self.refresh_backrest_page()
            self.set_status((f"⏸ Timer off for {job['plan_id']}." if on else f"▶ Timer on for {job['plan_id']}.")
                            if rc == 0 else f"❌ {out.strip()[-200:]}")
        elif bid == "btn-br-log":
            log = self._br_last_log(job)
            if not log:
                self.set_status("No runs yet.")
            else:
                text, err = read_root_file(str(log))
                self._show_text(f"📄 {log.name}", (text or err)[-20000:])
        elif bid == "btn-br-del":
            def go() -> None:
                if not self._prime_sudo():
                    return
                remove_br_job(job)
                self.state["backrest_jobs"] = [j for j in self._br_jobs() if j is not job]
                save_state(self.state)
                self.refresh_backrest_page()
                self.set_status(f"✅ Removed the job for {job['plan_id']}. Its snapshots stay in the repository.")

            self._confirm(f"Remove the job for '{job['plan_id']}'?", "Removes the timer, script and stored password. "
                          "The repository and all snapshots are kept.", "Remove", go, footer=AGREE_RESTORABLE)
        return True

