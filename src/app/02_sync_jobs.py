    # --- SYNC JOBS (app side) ---
    def _selected_sync_job(self, quiet: bool = False) -> dict | None:
        st = self.query_one("#syncs-table", DataTable)
        jobs = self.state.get("syncs", [])
        if st.cursor_row is not None and 0 <= st.cursor_row < len(jobs):
            return jobs[st.cursor_row]
        if not quiet:
            self.set_status("Select a sync job row first.")
        return None

    def _marker_cell(self, job: dict) -> str:
        cache = getattr(self, "sync_marker_cache", {})
        parts = []
        for loc in [job["source"]] + sync_dests(job):
            v = cache.get(loc)
            if v is None and not is_rclone_remote(loc):
                v = marker_status(loc)["state"]
            icon = MARKER_ICONS.get(v, "…")
            parts.append(icon + (" LOST" if v == "lost" else " REPLACED" if v == "replaced" else ""))
        return f"{parts[0]} · {' '.join(parts[1:])}"

    def _render_syncs_table(self) -> None:
        st = self.query_one("#syncs-table", DataTable)
        prev = st.cursor_row
        st.clear()
        for j in self.state.get("syncs", []):
            mode_label = {"bisync": "↔ Two-Way", "copy": "⇢ Copy"}.get(j.get("mode"), "→ One-Way")
            runs = SYNC_TRIGGER_SHORT.get(j.get("trigger", "manual"), "▶️ Manual")
            if j.get("trigger") == "realtime":
                runs += (f" ({SYNC_WATCH_CHOICES[sync_watch_sides(j)].lower()}, "
                         f"{fmt_duration(sync_timing(self.state, j, 'settle_seconds'))} delay)")
            if j.get("trigger", "").startswith("cron-"):
                runs += f" {j.get('schedule', '')}"
            if j.get("paused"):
                runs = "⏸ PAUSED · was " + runs
            st.add_row(j.get("label") or j["id"], sync_tool_label(j), mode_label, j["source"], j["dest"], runs,
                       sync_job_status(j), sync_last_run(j), self._marker_cell(j))
        if prev is not None and 0 <= prev < len(self.state.get("syncs", [])):
            st.move_cursor(row=prev)

    def _update_sync_summary_label(self) -> None:
        jobs = self.state.get("syncs", [])
        n = {t: sum(1 for j in jobs if j.get("trigger") == t) for t in dict(SYNC_TRIGGERS)}
        self.query_one("#sync-svc-status-label", Label).update(
            f"{len(jobs)} job(s): {n['realtime']} real-time, {n['cron-user'] + n['cron-root']} scheduled, "
            f"{n['manual']} manual · scripts in {sync_scripts_dir(self.state)}")

    def _check_sync_markers(self, announce: bool = False) -> None:
        locs = sorted({loc for j in self.state.get("syncs", []) for loc in [j["source"]] + sync_dests(j)
                       if shutil.which("rclone") or not is_rclone_remote(loc)})
        if not locs:
            self._render_syncs_table()
            if announce:
                self.notify("No sync jobs use a .sync marker yet.", title=".sync markers")
            return
        self.set_status(f"🔍 Checking .sync markers in {len(locs)} location(s)…")
        if announce:
            self.notify(f"Checking {len(locs)} location(s)…", title=".sync markers", timeout=3)
        self._sync_marker_worker(locs, announce)

    @work(thread=True, exclusive=True, group="sync-markers")
    def _sync_marker_worker(self, locs: list[str], announce: bool = False) -> None:
        # upgrade=True: markers that are present but not recorded yet get recorded now.
        def progress(done: int, total: int, loc: str) -> None:
            self.call_from_thread(self.set_status, f"🔍 Checking .sync markers… {done}/{total} ({loc})")

        res = check_markers(locs, upgrade=True, progress=progress)
        results = {loc: st["state"] for loc, st in res.items()}
        errors = {loc: st["marker"].get("error", "") for loc, st in res.items() if st["state"] == "unknown"}
        self.call_from_thread(self._sync_markers_checked, results, announce, errors)

    def _sync_markers_checked(self, results: dict, announce: bool = False, errors: dict | None = None) -> None:
        self.sync_marker_cache = {**getattr(self, "sync_marker_cache", {}), **results}
        if self.current_view == "view-syncs":
            self._render_syncs_table()
        bad = [loc for loc, v in results.items() if v in ("lost", "replaced")]
        missing = [loc for loc, v in results.items() if v == "missing"]
        unknown = [loc for loc, v in results.items() if v == "unknown"]
        ok = sum(1 for v in results.values() if v == "ok")
        if bad:
            msg = (f"🚫 .sync marker LOST or REPLACED in: {', '.join(bad)} — those jobs are blocked. If a drive or "
                   "mount dropped off, reconnect it and Re-check; otherwise see 🛟 Lost .sync Markers….")
        elif missing:
            msg = f"⚠️ No .sync marker in: {', '.join(missing)}"
        else:
            msg = f"✅ All {ok} .sync marker(s) checked and OK."
        if unknown:
            msg += " ⚠️ Couldn't check: " + "; ".join(f"{loc} ({(errors or {}).get(loc, '?')})" for loc in unknown)
        self.set_status(msg)
        if announce:
            summary = (f"{ok} OK · {len(missing)} missing · {len(bad)} lost/replaced · {len(unknown)} couldn't check")
            self.notify(msg if (bad or missing or unknown) else summary, title=".sync markers",
                        severity="error" if bad else "warning" if (missing or unknown) else "information",
                        timeout=12 if (bad or unknown) else 6)

    def _validate_sync_job(self, res: dict, editing: dict | None) -> str | None:
        why = ssh_policy_problem([res["source"]] + sync_dests(res))
        if why:
            return why
        problem = sync_loop_problem(res["source"], sync_dests(res), self.state.get("mounts", []))
        if problem:
            return problem
        if res.get("snap_view") and (res.get("trigger") != "cron-root" or
                                     res.get("mode", "oneway") not in ("oneway", "copy")):
            # (every save — else a 📸 sync switched to two-way or your own crontab would quietly read live files)
            return ("📸 Sync from a snapshot needs a one-way or copy job on root's schedule (🔒 as root): taking a "
                    "snapshot needs root, and a two-way sync writes back into the folder. Untick 📸, or keep those.")
        if res.get("snap_view") and (not (editing or {}).get("snap_view") or (editing or {}).get("source") != res["source"]):
            why = snapview_problem([res["source"]], [d for d in sync_dests(res) if d.startswith("/")])
            if why:
                return f"📸 Not from a snapshot: {why}."
        if res.get("mode", "oneway") in ("oneway", "copy"):
            # (only while Path 2 stays the same too: a new Path 2 full of files would be emptied by the first run)
            same = editing is not None and editing.get("source") == res["source"] and \
                editing.get("mode", "oneway") == res.get("mode", "oneway") and \
                set(sync_dests(editing)) == set(sync_dests(res))
            # a job you already run with an empty Path 1 (an inbox that gets emptied) isn't stopped from being edited
            why = sync_source_problem(res["source"], "copy" if same else res.get("mode", "oneway"), res.get("trigger") == "cron-root")
            if why and editing is not None and editing.get("source") == res["source"] and \
                    path_look(res["source"]) in ("", "?"):
                # an unplugged drive mustn't stop you from changing the job's schedule or label: the job itself
                # won't run while Path 1 (and its .sync marker) is missing
                self.notify(f"Path 1 ({res['source']}) isn't there right now (drive unplugged?). Saved anyway — the "
                            "job won't run until it's back.", severity="warning", timeout=10)
                why = None
            if why:
                return why
        why = opposing_sync_problem(res, self.state.get("syncs", []), self.state.get("mounts", []), editing)
        if why:
            return why
        for j in self.state.get("syncs", []):
            if j is editing:
                continue
            if j["source"] == res["source"] and set(sync_dests(j)) & set(sync_dests(res)):
                return f"Job '{j.get('label') or j['id']}' already syncs {res['source']} to that destination."
        return None

    def _open_sync_editor(self, existing: dict | None = None, prefill: dict | None = None) -> None:
        def handle(res: dict | None) -> None:
            if res:
                self._save_sync_job(res, existing)
                if self.current_view == "view-rsync":
                    self.refresh_rsync_page()

        self.push_screen(SyncJobModal(existing=existing, remotes=self.remotes_list, prefill=prefill,
                                      validate=lambda r: self._validate_sync_job(r, existing)), handle)

    def _save_sync_job(self, res: dict, existing: dict | None) -> None:
        if existing is None:
            # a new sync to a cloud remote: encryption is asked FIRST — before anything is saved or run (a real-time
            # job would copy straight away), and before the other checks, so none of them is asked twice
            asked = list(res.get("_crypt_asked") or [])
            plain = [d for d in sync_dests(res) if plain_cloud_remote(d) and not remote_trusted(self.state, d)
                     and plain_cloud_remote(d) not in asked]
            if plain:
                self._crypt_ask_new_sync(res, plain)
                return
        if not res.get("_shared_ok") and (existing is None or existing.get("mode") != res.get("mode")
                                          or set(sync_dests(existing)) != set(sync_dests(res))):
            meet = shared_mirror_dest(res, self.state.get("syncs", []), self.state.get("mounts", []), existing)
            if meet:
                self._confirm("⚠️ Two syncs into the same place", "A mirror makes Path 2 the same as Path 1: whatever isn't "
                              "in Path 1 is deleted there. Here:\n  • " + "\n  • ".join(meet) + "\n\nEach run would undo "
                              "the other one. Safer: give each sync its own folder in Path 2, or use Copy mode for both "
                              "(it never deletes).", "Save it anyway",
                              lambda: self._save_sync_job({**res, "_shared_ok": True}, existing), "error")
                return
        # (another scheduled job on the same folder starts within minutes: a gentle note with a free time — safe
        # either way: each has its own snapshot, and writers wait for each other — it only doubles the disk's load)
        if not res.get("_gap_ok"):
            near = schedule_neighbours(self.state, {**(existing or {}), **res})
            if near:
                again = (lambda r: self._save_sync_job({**r, "_gap_ok": True}, existing))
                moved = schedule_shifted(self.state, {**(existing or {}), **res})
                lines = "\n".join(f"  • {n} — {g} min apart" if g else f"  • {n} — at the same minute" for n, g in near)
                self._menu_fns(
                    f"⏱ Starts within {SCHEDULE_GAP_MIN} minutes of another job on the same folders:\n{lines}\n"
                    "That's safe (each reads its own snapshot; two jobs writing into one place wait for each other), "
                    "but both load the same disk at once, and a writer may wait. Spread them out?",
                    ([(f"⏱ Move this one to '{moved}' (suggested)", lambda: again({**res, "schedule": moved}))]
                     if moved else []) +
                    [("Keep the schedule as it is", lambda: again(res))])
                return
        # (what its remote sides can't do — looked at for real: an edit that keeps the size, unseen; WebDAV moves)
        # (asked when it's new, or its places or mode changed — not at every edit)
        changed_where = existing is None or existing.get("source") != res.get("source") or \
            set(sync_dests(existing)) != set(sync_dests(res)) or existing.get("mode") != res.get("mode")
        if not res.get("_cmp_ok") and changed_where and \
                any(is_rclone_remote(x) for x in [res.get("source", "")] + sync_dests(res)):
            def checked(found: dict) -> None:
                self.set_status("")
                again = (lambda r: self._save_sync_job({**r, "_cmp_ok": True}, existing))
                two = res.get("mode") == "bisync"
                parts = []
                if found["moves"]:
                    parts.append("⚠️ Moving a test file failed on:\n  " + "\n  ".join(found["moves"]) + "\n\nThere, "
                                 "every overwrite, rename and delete would fail too (often a proxy in front of the "
                                 "server dropping its port number). Fix that first — or use the server's own rclone "
                                 "type (Seafile: 'seafile', not WebDAV).")
                if found["blind"] and not (two and res.get("download_hash")):
                    parts.append(
                        "These keep neither file times nor checksums:\n  " + "\n  ".join(found["blind"]) + "\n\n"
                        "So a file edited without changing its size is never noticed there — fine for photos and "
                        "movies (edited files change size), not for documents or databases."
                        + ("\n\nTwo-way: an edit like that is lost silently, and 'newer wins' can't apply. Safer: "
                           "compare files by checksum (each run reads every file on both sides — slow on big "
                           "folders), or a one-way sync." if two else ""))
                if not parts:
                    again(res)
                    return
                if two and found["blind"] and not res.get("download_hash"):
                    self._menu_fns("⚠️ " + "\n\n".join(parts), [
                        ("🔍 Turn on 'compare files by checksum' and save", lambda: again({**res, "download_hash": True})),
                        ("Save without it (I agree: same-size edits can be lost)…",
                         lambda: self._confirm("⚠️ Two-way without file times or checksums", "\n\n".join(parts),
                                               "Save it anyway", lambda: again(res), "error"))])
                    return
                self._confirm("⚠️ What the other side can't do", "\n\n".join(parts), "Save anyway",
                              lambda: again(res), "error" if found["moves"] else "warning")
            self._in_background(lambda: remote_sync_checks({**(existing or {}), **res}), checked,
                                "⏳ Checking what the remote side can do…")
            return
        # (first, before any other question — nothing has been asked or changed yet, so going on asks each once)
        if not res.get("_unsafe_ok"):   # (looked at off the screen's thread: a share can be slow; the flag is
            # carried through the dry run's own return here, removed just before saving)
            def looked(found: dict) -> None:
                self.set_status("")
                again = (lambda: self._save_sync_job({**res, "_unsafe_ok": True}, existing))
                parts = []
                if found["damage"]:
                    parts.append(
                        "A two-way sync can damage these:\n  • " + "\n  • ".join(found["damage"]) + "\n\n"
                        "• A database in use is two files (the database and its -wal journal). They're synced apart, "
                        "so the other computer can end up with rows missing, or a database that won't open.\n"
                        "• A Git repository edited on two computers ends up with its history split. Use git push / "
                        "pull for it instead.\n"
                        "• A virtual machine disk that's running is copied in the middle of being written.\n"
                        "Safer: put them on this sync's skip list, and protect them with a backup instead.")
                if found["private"]:
                    parts.append(
                        "These are private (only you can read them):\n  • " + "\n  • ".join(found["private"]) +
                        "\n\nThe other side of this sync is a remote or a drive without Unix permissions (exFAT, "
                        "NTFS, a Windows share), so permissions don't travel there: on the other end they arrive "
                        "readable by everyone on that computer. Safer: leave private files "
                        "(keys, password databases, ~/.ssh) out of syncs, or sync them only between folders this "
                        "computer reaches, where they're kept private.")
                if found.get("unsure"):
                    parts.append(f"This sync's folders couldn't be looked through ({found['unsure']}), so nobody checked for a database in "
                                 "use, a Git repository or private files in them. If you know what's in there, go on.")
                if not parts:
                    again()
                    return
                self._confirm("⚠️ Check what this sync would carry", "\n\n".join(parts), "Save anyway", again,
                              "error" if found["damage"] else "warning")
            self._in_background(lambda: sync_unsafe_data(res), looked, "⏳ Looking at what this sync would carry…")
            return
        # a mirror deletes on Path 2 whatever isn't in Path 1: a new one, or a two-way job switched to one — what it
        # would do is shown first (a dry run), before anything is saved or run (a real-time job starts at once)
        if res.get("tool", "rclone") == "rclone" and res.get("mode") == "oneway" and not res.get("_previewed") and \
                (existing is None or existing.get("mode") != "oneway" or existing.get("source") != res.get("source")
                 or set(sync_dests(existing)) != set(sync_dests(res))):
            self._sync_preview(res, existing)
            return
        create_marker = res.pop("create_marker", False)
        trigger = res["trigger"]
        # (cron only for a sync already on cron: a new schedule runs on a systemd timer — no cron daemon needed)
        on_cron = trigger.startswith("cron-") and sync_on_cron({**(existing or {}), "trigger": trigger}) and \
            str((existing or {}).get("trigger", "")).startswith("cron-")
        need = {"realtime": ["inotifywait"], "cron-user": ["cron"] if on_cron else [],
                "cron-root": (["cron"] if on_cron else []) + ["sudo"]}.get(trigger, [])
        locs = [res["source"]] + sync_dests(res)
        if any(is_rclone_remote(x) for x in locs):
            need.append("rclone")
        if res.get("tool") == "rsync":
            need += ["rsync"] + (["ssh"] if any(is_ssh_location(x) for x in locs) else [])
        note = ""
        if need and not self.require_dep_ids(need, f"Sync job ({SYNC_TRIGGER_SHORT[trigger]})"):
            res["trigger"] = "manual"
            note = (f" Saved as manual for now — install what's missing (see the prompt), then Edit the job and "
                    f"choose {SYNC_TRIGGER_SHORT[trigger]} again.")
        if res["trigger"] == "cron-root" and not res.get("root_reads_user") and not res.get("_root_read_ok"):
            reads = root_read_foreign_folders(res)
            if reads:   # root READING a user's folder: they could swap a folder there for a link to /etc or /root
                self._confirm(
                    "⚠️ Root would read folders a user controls",
                    "This job runs as root, and it reads:\n  " + "\n  ".join(reads) + "\n\nAnything running as that user "
                    "(malware, a bad script) could swap a folder there for a link to /etc or /root, and root would "
                    "copy those files — passwords, keys — to the other side.\n\nSafer: run the job as you (🕒 your own "
                    "crontab): it reads your folders just the same. Until you agree here, the job refuses to run as "
                    "root on these folders.", "Run it as root anyway",
                    lambda: self._save_sync_job({**res, "root_reads_user": True, "_root_read_ok": True,
                                                 "create_marker": create_marker}, existing),
                    "error")
                return
        if not res.get("_root_read_ok") and (res["trigger"] != "cron-root" or not root_read_foreign_folders(res)):
            res["root_reads_user"] = False     # (an agreement is for the folders it was given about — not kept after)
        if res["trigger"] == "cron-root" and not res.get("_root_ok"):
            foreign = root_written_foreign_folders(res)
            if foreign:   # root writing and deleting in a user's folder: said plainly, then it's your choice
                self._confirm(
                    "⚠️ Root would write in folders others control",
                    "This job runs as root, and it writes and deletes in:\n  " + "\n  ".join(foreign) +
                    "\n\nAnything running as that user could put a link there and make root's sync write or delete "
                    "somewhere else on the system. Safer: run the job as you (🕒 scheduled, as you), or sync into a "
                    "folder that only root can change.", "Save anyway",
                    lambda: self._save_sync_job({**res, "_root_ok": True, "create_marker": create_marker}, existing),
                    "warning")
                return
        places_ok_now = bool(res.pop("_places_ok", False))
        if res.get("trigger") == "cron-root" and res.get("root_reads_user") and not places_ok_now:
            changed = sync_place_changes(self.state, {**(existing or {}), **res, "id": (existing or {}).get("id", "")})
            if changed:   # (a folder now leads elsewhere than when saved: you look first, typed)
                self._confirm("⚠️ Folders lead somewhere else now", "This root sync reads folders of yours, and since it "
                              "was last saved they lead somewhere else:\n  " + "\n  ".join(changed) + "\n\nIf you "
                              "moved them, that's expected: confirm, and root syncs the new place from now on. If you "
                              "didn't, something running as you may have swapped a folder for a link — cancel and look "
                              "first.", "They're mine, sync the new place",
                              lambda: self._save_sync_job({**res, "_places_ok": True, "create_marker": create_marker},
                                                          existing), "error")
                return
            places_ok_now = True
        # (what was answered on the way here — kept until now, so no question or dry run comes twice; never saved)
        then = res.pop("_saved", None)     # (called with the job once it's saved; carried through every question until here)
        for k in ("_previewed", "_unsafe_ok", "_gap_ok", "_shared_ok", "_cmp_ok", "_root_read_ok", "_root_ok", "_crypt_asked"):
            res.pop(k, None)
        if res["trigger"] == "cron-root" or (existing or {}).get("trigger") == "cron-root":
            if not self._prime_sudo():
                self.set_status("Root-scheduled jobs need sudo; nothing was changed.")
                return
        # (a command of yours root doesn't run yet: shown last, when sudo is ready and everything else was answered)
        probe = {**(existing or {}), **res, "id": (existing or {}).get("id")}
        if not existing:
            probe["id"] = make_sync_id(probe, {j["id"] for j in self.state["syncs"]})      # (the one it will have: a yes is for that job alone)
        cmds = root_commands_new("sync", probe) if res.get("trigger") == "cron-root" else []

        def commit() -> None:
            old = dict(existing) if existing else None
            if existing:
                existing.update(res)
                job = existing
            else:
                job = {**res}
                job["id"] = make_sync_id(job, {j["id"] for j in self.state["syncs"]}) if not cmds else probe["id"]
                self.state["syncs"].append(job)
                self.set_timer(1.5, lambda: self._offer_sync_merge(job["id"]))
            if str(job.get("trigger", "")).startswith("cron-") and not str((old or {}).get("trigger", "")).startswith("cron-"):
                job["scheduler"] = "timer"   # (a new schedule runs on a systemd timer; one already on cron stays until moved)
            if places_ok_now:          # (looked at — or nothing to look at — just now: this save may record the places)
                SYNC_PLACES_OK.add(job["id"])
            save_state(self.state)
            if then:
                self._sync_saved_then = {**getattr(self, "_sync_saved_then", {}), job["id"]: then}
            ROOT_CMDS_OK.update((job_stem("sync", job), c) for c in cmds)
            self.set_status(f"⏳ Saving sync job {job['id']}…")
            self._sync_save_worker(job, old, create_marker, note)

        def commands() -> None:
            if cmds:
                self._root_commands_ask([("sync", {**probe, "label": probe.get("label") or "This sync"}, cmds)], commit,
                                        lambda: self._result("🔐 Root's commands", True, "Nothing was saved. Open the sync again and take the command out of its "
                                                             "pre-sync steps, or let it run as you instead of as root."))
            else:
                commit()
        # (an rclone setting root hasn't been allowed yet comes first)
        self._root_rclone_first([("sync", probe)], commands, lambda: self._result(
            "🔐 Root's rclone settings", True, "Nothing was saved. Take that setting out of the remote (rclone config), or let the sync run as you "
            "instead of as root."))

    @work(thread=True, group="sync-save")
    def _sync_save_worker(self, job: dict, old: dict | None, create_marker: bool, note: str) -> None:
        marker_errs = []
        root = _root_hook("sync", job) or bool(old and _root_hook("sync", old))      # (root's before, or from now on)
        ok_h, msg_h = (True, "") if root else install_pre_hook("sync", job)
        if create_marker:
            for loc in [job["source"]] + sync_dests(job):
                # Path 1 of a one-way / copy job is never created: a mistyped or missing source folder must stop
                # the job, not become an empty folder that then gets mirrored over Path 2.
                make = not (loc == job["source"] and job.get("mode", "oneway") in ("oneway", "copy"))
                ok, err = ensure_sync_marker(loc, self.state.get("mounts", []), create_folder=make)
                if not ok:
                    marker_errs.append(f"{loc}: {err}")
        ok, msg = apply_sync_job(self.state, job, old)
        if root and (ok or job["id"] in SYNC_TORN_DOWN):      # (root's steps only once the job itself went through: refused, root goes on with the old ones)
            ok_h, msg_h = install_pre_hook("sync", job)
        if not ok_h:
            note += f" ⚠️ its steps weren't written: {msg_h}"
            self.call_from_thread(self._result, "🗄️ Pre-sync steps", False, f"The steps before {sync_name(job)} weren't written, so it runs without them:\n\n{msg_h}")
        if ok and old:
            # (a destination dropped or changed, or a mode change: those places' kept copies have no run to clear them)
            gone = set(sync_kept_locations(old)) - set(sync_kept_locations(job))
            if gone:
                self.call_from_thread(self._sync_kept_offer, old, "its destination changed", gone)
        if not ok and old and job["id"] not in SYNC_TORN_DOWN:
            # refused before anything changed: the job keeps running the way it did, so it's shown that way too
            job.clear()
            job.update(old)
            if not root:
                install_pre_hook("sync", job)   # (its steps were already rewritten for the new settings: put back)
            msg += " — nothing was changed; the job still runs as before."
        cron_warn = sync_on_cron(job) and not cron_daemon_running()
        too_old = job_tool_problem("sync", job)
        if too_old:
            note += f" ⚠️ {too_old}"
        if job.get("mode") == "bisync" and not job.get("download_hash"):
            for loc in [job["source"]] + sync_dests(job):
                lim = remote_compare_limits(loc)
                if not lim["modtime"] and not lim["hash"]:
                    note += (f" ⚠️ {split_remote_spec(loc)[0]} can't tell rclone modification times or checksums, so "
                             "two-way sync only notices new, deleted or resized files there (and 'newer wins' "
                             "can't apply). Edit the job and tick 'compare files by checksum' to catch every edit.")
                    break
        self.call_from_thread(self._sync_saved, job, ok, msg, marker_errs, note, cron_warn, old is None)

    def _sync_pause_toggle(self, job: dict | None = None) -> None:
        """⏸ Pause / ▶ Resume a sync job: its watcher or cron line goes away (or comes back); the job, its script and
        every setting stay as they are. Sync now still works by hand."""
        job = job or self._selected_sync_job()
        if not job:
            return
        if job.get("trigger") == "cron-root" and not self._prime_sudo():
            return
        old = json.loads(json.dumps(job))
        job["paused"] = not job.get("paused")
        if not job["paused"]:
            job.pop("paused")
        ok, msg = apply_sync_job(self.state, job, old)
        if not ok:
            left = sync_put_back(self.state, job, old)
            msg += f"\n\n{left}" if left else ""
        save_state(self.state)
        if ok:
            log_activity("Sync", f"{'Paused' if job.get('paused') else 'Resumed'} sync job "
                         f"{job.get('label') or job['id']}", msg)
        self.refresh_all()
        pause = not old.get("paused")
        self._result(("⏸ Paused" if ok else "⏸ Pause") if pause else ("▶ Resumed" if ok else "▶ Resume"), ok,
                     (f"'{job.get('label') or job['id']}' is paused: it runs only when you start it (▶ Sync now). "
                      "Its settings are kept — Resume brings its watcher / schedule back." if job.get("paused") else
                      f"'{job.get('label') or job['id']}' runs again as set up.") if ok else msg)

    # ----- a two-way sync held because everything on one side was deleted: you decide -----
    def _sync_manychanged_back(self, job: dict) -> None:
        """↩ A "many files changed" hold that wasn't you (ransomware?): that side made the same as the other side again;
        what's replaced there is moved aside, never destroyed."""
        h = sync_hold(job)
        if not h or h["kind"] != "manychanged" or h.get("side") not in (1, 2):
            self._result("↩ Bring the files back", False, "Nothing to bring back — the hold is gone or is from an "
                         "older version (press ▶ Sync now: it's checked again).")
            return
        if job.get("trigger") == "cron-root":
            self._result("↩ Bring the files back", False, "This job runs as root (with root's own rclone setup) — "
                         "copy the files back from the other side by hand, or restore them from your backup.")
            return
        here, other = (job["source"], job["dest"]) if h["side"] == 1 else (job["dest"], job["source"])
        stamp = time.strftime("%Y-%m-%d_%H%M%S")

        def go() -> None:
            # (by the job's own script, with its locks: a run starting meanwhile saw the files not back yet as deleted, and
            # deleted the good copies too. Cut off, its next run finishes this first)
            def after(rc: int | None) -> None:
                if rc == 0:
                    log_activity("Sync", f"Brought the files back for {job.get('label') or job['id']}",
                                 f"{other} → {here}; replaced files in .backupmanager-kept/replaced-{stamp}")
                    self._result("↩ Files brought back", True, f"{here} is the same as {other} again, and the sync ran. Every "
                                 f"file that was replaced or removed there is in {here}/.backupmanager-kept/replaced-{stamp} "
                                 "(hidden, never synced) — an edit of yours made meanwhile is in there too. It's cleared "
                                 f"after the job's {sync_keep_days(job) or 1} day(s), like its other kept copies.")
                elif rc in (3, 4, 12, 13, 14, 15):
                    self._result("↩ Bring the files back", False, "Not started: another run is going, or a side isn't there or "
                                 "is full (see the line at the bottom). Nothing was changed. Try again in a few minutes.")
                else:
                    self._result("↩ Bring the files back", False, f"It didn't finish: some files may not be back in {here} yet. "
                                 f"Nothing is deleted in {other}: the next run of this sync goes on with this first, before it "
                                 f"syncs anything. What was replaced is in {here}/.backupmanager-kept/replaced-{stamp}. Why it "
                                 "stopped: 📜 its log.")
            self.trigger_manual_sync(job, bring=(int(h["side"]), stamp), allow_dest=h.get("dest", ""), after=after)
        self._confirm("↩ Bring the files back from the other side?",
                      f"{h.get('changed', '?')} files on {here} were changed or deleted, and you didn't mean it. This "
                      f"makes {here} the same as {other} again (where the files are still as they were). Every file on "
                      f"{here} that's replaced or removed is MOVED into a hidden .backupmanager-kept/replaced-{stamp} "
                      "folder there — nothing is destroyed. If it was ransomware: clean this computer first (or it "
                      "starts again), and check your backups too.", "Bring Them Back", go, "error",
                      footer=f"Nothing is deleted at once: what's replaced is kept {sync_keep_days(job) or 1} day(s) in "
                             ".backupmanager-kept, then cleared.")

    def _sync_emptied_apply(self, job: dict) -> None:
        gone = sync_emptied(job)
        if not gone:
            self._result("🗑 Apply the deletion", True, "Nothing is waiting — the last run went through.")
            return
        if job.get("trigger") == "cron-root":
            self._result("🗑 Apply the deletion", False, "This job runs as root (with root's own rclone setup) — "
                         "move the files aside on the other side by hand, then press ▶ Sync now.")
            return
        here, other = (job["source"], job["dest"]) if gone == 1 else (job["dest"], job["source"])
        stamp = time.strftime("%Y-%m-%d_%H%M%S")

        def go() -> None:
            def work() -> None:
                gone_side = job["source"] if sync_emptied(job) == 1 else job["dest"]
                if marker_status(gone_side).get("state") not in ("ok", None):
                    self.call_from_thread(self._result, "🗑 Apply the deletion", False,
                                          f"{gone_side} isn't there right now (its .sync marker is missing) — a drive "
                                          "or server that dropped out, not a deletion. Nothing was moved.")
                    return
                still = emptied_side_still_empty(job)       # (a file put back since: nothing is moved)
                if still is not True:
                    self.call_from_thread(self._result, "🗑 Apply the deletion", False,
                                          f"{here} " + ("has files again" if still is False else "can't be read right "
                                                        "now") + " — nothing was moved. Press ▶ Sync now: it syncs as "
                                          "usual from there.")
                    return
                rc, out = _run_quiet(emptied_move_cmd(job, stamp), timeout=None)   # (as long as it takes: cut off
                # half-way, the files already moved looked deleted)
                self.call_from_thread(done, rc, out)

            def done(rc: int, out: str) -> None:
                if rc != 0:
                    self._result("🗑 Apply the deletion", False, f"Moving the files aside on {other} didn't finish. "
                                 f"Some may already be in .backupmanager-kept/deleted-{stamp} there; the rest are "
                                 "where they were. Run this again to move the rest, or move them back out of that "
                                 f"folder — it's cleared after the job's days.\n\n{out.strip()[-500:]}")
                    return
                log_activity("Sync", f"Applied 'everything deleted' of {job.get('label') or job['id']}",
                             f"{other} → .backupmanager-kept/deleted-{stamp}")
                self.trigger_manual_sync(job, force_resync=False)
                self._result("🗑 Apply the deletion", True, f"The files on {other} were moved into "
                             f".backupmanager-kept/deleted-{stamp} there (hidden, never synced — cleared after the job's "
                             f"{sync_keep_days(job) or 1} day(s), like its other kept copies; sooner if that disk gets "
                             "nearly full). Both sides are empty now; the sync runs again.")
            self.set_status(f"⏳ Moving the files on {other} aside…")
            self.run_worker(work, thread=True, group="sync-emptied")
        self._confirm(f"🗑 Everything in {here} was deleted", f"Since the last sync every file in {here} was deleted. "
                      f"Two-way sync doesn't copy that on its own. Apply it: the files on {other} are MOVED into a "
                      f"hidden .backupmanager-kept/deleted-{stamp} folder there, kept for {sync_keep_days(job) or 1} "
                      "day(s) and then DELETED. Then both sides are empty.\n\nNot what you meant (a mistake, a wiped "
                      "folder)? Cancel and choose ↩ bring them back instead.", "Delete Them There Too", go,
                      # (three presses of Enter did this: the first line of the menu, the button in focus, no "I agree")
                      variant="error", footer=f"[bold red]After {sync_keep_days(job) or 1} day(s) these files are gone from both "
                      "sides.[/bold red] Until then they can be taken back out of that folder.")

    def _sync_preview(self, res: dict, existing: dict | None) -> None:
        # (shown while it runs — on a big folder it takes minutes; nothing is saved until it's done and you've seen it)
        state = {"proc": None, "cancelled": False}

        def cancel() -> None:
            state["cancelled"] = True
            p = state["proc"]
            if p and p.poll() is None:
                p.terminate()
        box = WorkingModal("👁 Checking what this mirror would do — nothing is changed",
                           "Before the job is saved, a practice run (dry run) compares the folders: what the first "
                           "real run would copy, and what it would DELETE on the other side. You're shown that, then "
                           "the job is saved. A big folder takes a few minutes. (It shows in ⚡ Active Running Sync "
                           "Jobs as a preview.)", cancel)
        self.push_screen(box)

        def work() -> None:
            excl = rclone_job_excludes(res)   # (the run's own list — the preview never shows deletes it won't do)
            copies, deletes, errs = 0, [], []
            dests = sync_dests(res)
            for n, d in enumerate(dests, 1):
                if state["cancelled"]:
                    self.call_from_thread(stopped)
                    return
                out_lines = []
                rc = 1
                try:      # (rclone says what it would do on stderr — read as it comes, so the box can show it)
                    p = subprocess.Popen(["rclone", "sync", res["source"], d, "--dry-run", "--log-level", "NOTICE"] +
                                         [x for pat in excl for x in ("--exclude", pat)], stdout=subprocess.PIPE,
                                         stderr=subprocess.STDOUT, text=True, errors="replace")
                    state["proc"] = p
                    last = 0.0
                    for ln in p.stdout:
                        out_lines.append(ln.rstrip("\n"))
                        if "Skipped copy" in ln or "Skipped update" in ln:
                            copies += 1
                        elif "Skipped delete" in ln:
                            deletes.append(f"{d}: " + ln.split(": Skipped delete")[0].split("NOTICE: ")[-1])
                        if time.time() - last > 0.5:
                            last = time.time()
                            self.call_from_thread(box.update_status, (f"Destination {n} of {len(dests)}: " if
                                                                      len(dests) > 1 else "") +
                                                  f"{copies} to copy, {len(deletes)} to delete found so far")
                    rc = p.wait()
                except OSError as e:
                    out_lines.append(str(e))
                if state["cancelled"]:
                    self.call_from_thread(stopped)
                    return
                out = "\n".join(out_lines)
                if rc != 0 and "Skipped" not in out:
                    errs.append(f"{d}: {(out.strip().splitlines() or ['?'])[-1][-160:]}")
            self.call_from_thread(ask, copies, deletes, errs)

        def stopped() -> None:
            box.close()
            self.set_status("👁 Preview cancelled — the sync job was NOT saved. Save it again when you're ready.")

        def go() -> None:
            self._save_sync_job({**res, "_previewed": True}, existing)

        def ask(copies: int, deletes: list[str], errs: list[str]) -> None:
            if state["cancelled"]:          # (Cancel pressed as the last dry run ended: still cancelled)
                stopped()
                return
            box.close()
            self.set_status("")
            if errs:
                self._confirm("👁 Couldn't preview it", "The dry run didn't go through — " + "; ".join(errs) +
                              "\n\nSave it anyway? (Its runs are protected by the deletion limit.)", "Save It Anyway",
                              go, variant="warning")
                return
            if not deletes:
                self.notify(f"👁 Preview: {copies} file(s) to copy, nothing to delete.", timeout=6)
                go()
                return
            sample = "\n".join(f"  🗑 {x}" for x in deletes[:12]) + ("\n  …" if len(deletes) > 12 else "")
            self._confirm(f"👁 This mirror would DELETE {len(deletes)} file(s)",
                          f"A mirror makes Path 2 the same as Path 1: files that are only on Path 2 are deleted. "
                          f"The first run would copy {copies} file(s) and delete {len(deletes)}:\n\n{sample}\n\n"
                          "Not what you want? Cancel and choose 'copy' (never deletes) or two-way.",
                          f"Save — Delete Those {len(deletes)}", go, variant="error")
        self.run_worker(work, thread=True, group="sync-preview")

    def _sync_kept(self, job: dict) -> None:
        """🗂 What a sync kept instead of throwing away — cleared by its script after the job's days; here, all of it
        can go now (typed "I agree")."""
        self.set_status("⏳ Looking for kept copies…")

        def work() -> None:
            folders = sync_kept_folders(job, self.state)
            self.call_from_thread(show, folders, sync_kept_size(folders) if folders else "")

        def show(folders: list[dict], size: str) -> None:
            if not folders:
                self._result("🗂 Kept copies", True, "Nothing kept for this job — no file it deleted or replaced is "
                             "waiting.")
                return
            kd = sync_keep_days(job)
            text = ("What this sync deleted or replaced, kept in dated folders "
                    + (f"for {kd} days — each run clears what's older by itself" if kd else
                       "— keeping is off for this job: its next run clears them")
                    + {"room": " (the oldest go earlier when that disk is getting full; the last 7 days stay)", "clear": " (and at once when that disk has "
                       "less than 10% free)"}.get(adv_value(job, "keep_low"), "") + f". {len(folders)} folder(s), {size}:\n\n"
                    + "\n".join(f"  {f['path']}" for f in folders))
            self._confirm(f"🗂 {len(folders)} kept folder(s)", text + "\n\nDelete them all now? What's in them is "
                          "gone for good.", f"Delete All {len(folders)} Now",
                          lambda: self._sync_kept_delete(job, folders), variant="error")
        self.run_worker(work, thread=True, group="sync-kept")

    def _sync_kept_delete(self, job: dict, folders: list[dict], then=None) -> None:
        """Delete the given kept folders of a job (already agreed to), in the background; then() after, if given."""
        def gone() -> None:
            bad = []
            for f in folders:
                if f["path"].startswith("/"):
                    p = f["path"]
                    # (only a real folder named as the script names them — never a link put in its place)
                    legacy = str(sync_run_dirs(job)["bisync"] / "kept") + "/"   # (where older versions kept them)
                    rc = 1 if os.path.islink(p) or (".backupmanager-kept" not in p and not p.startswith(legacy)) else \
                        subprocess.run(["rm", "-rf", "--", p], capture_output=True).returncode
                else:
                    rc = _run_quiet(["rclone", "purge", f["path"]], timeout=600)[0]
                if rc != 0:
                    bad.append(f["path"])
            log_activity("Sync", f"Deleted {len(folders) - len(bad)} kept-copy folder(s) of "
                         f"{job.get('label') or job['id']}", ", ".join(bad))
            self.call_from_thread(self._result, "🧹 Kept copies", not bad,
                                  f"Deleted {len(folders) - len(bad)} kept folder(s)." +
                                  (f"\nCouldn't delete: {', '.join(bad)}" if bad else ""))
            if then:
                self.call_from_thread(then)
        self.run_worker(gone, thread=True, group="sync-kept")

    def _sync_kept_offer(self, job: dict, why: str, only: set[str] | None = None) -> None:
        """The owner's choice (round 6): a removed job, or one whose destination changed, has no script left to clear
        its kept copies — offer to delete them (size shown, typed "I agree"); declined: where they are is said."""
        def work() -> None:
            folders = [f for f in sync_kept_folders(job, self.state) if only is None or f["where"] in only]
            if folders:
                self.call_from_thread(ask, folders, sync_kept_size(folders))

        def ask(folders: list[dict], size: str) -> None:
            where = "\n".join(f"  {f['path']}" for f in folders)

            def declined() -> None:
                log_activity("Sync", f"Kept copies of {job.get('label') or job['id']} left in place ({why})", where)
                self._show_text("🗂 Kept copies left in place", "Nothing clears these any more — delete them by hand "
                                "when you no longer need them:\n\n" + where)
            self._confirm(f"🗂 Delete this job's kept copies too? ({size})",
                          f"{why.capitalize()}: no run of it clears its kept copies any more. {len(folders)} dated "
                          f"folder(s) of files it deleted or replaced, {size}:\n\n{where}\n\nDelete them now? "
                          "What's in them is gone for good. (No: they stay, and you're told where.)",
                          f"Delete {len(folders)} Kept Folder(s)", lambda: self._sync_kept_delete(job, folders),
                          variant="error", on_cancel=declined)
        self.run_worker(work, thread=True, group="sync-kept")

    def _sync_hold_apply(self, job: dict) -> None:
        """A held run — more deletions than the limit (a mirror) or rclone's "too many deletes" (two-way): run it once
        with your approval. Typed "I agree": what's deleted on Path 2 of a mirror is gone (a two-way run keeps it aside
        when rclone can)."""
        h = sync_hold(job)
        if not h:
            self._result("Held sync", True, "Nothing is waiting — the last run went through.")
            return
        # (the job's own keeping — 7/14/30 days, or off — never a number written here)
        kd = sync_keep_days(job)
        kept = f"kept {kd} days" if kd else "kept only until the next run (keeping is off for this job)"
        if h["kind"] == "deletes":
            what = (f"{h['n']} files that are no longer in {job['source']} will be DELETED in {h['dest']} "
                    "(more than the mirror's limit, or everything — its source is empty but for its .sync marker: "
                    "that's why it stopped). Check first that they vanished from "
                    f"{job['source']} on purpose: if not, put them back there and press ▶ Sync now instead.")
            if h.get("changed"):
                what += (f"\n\n[bold red]And {h['changed']} of the {h['total']} files there would be REPLACED: most of {escape_markup(job['source'])} changed at "
                         "the same time.[/bold red] Ransomware encrypting files looks like this: open a few of them first.")
        elif h["kind"] == "mirrorchanged":
            what = (f"{h['changed']} of the {h['total']} files in {h['dest']} would be REPLACED, because most of {job['source']} changed "
                    "since the last run. Ransomware encrypting files looks like this — open a few of them in "
                    f"{job['source']} first. If the change is right (you re-tagged or converted many files), approving copies it "
                    "across once; the versions from before go into a dated .backupmanager-kept folder, " + kept + "."
                    + (f"\n\n[bold red]And {h['gone']} files there would be DELETED at the same time.[/bold red]" if h.get("gone") else ""))
        elif h["kind"] == "allchanged":
            what = (f"Every file in one side of {job['source']} ⇄ {h['dest']} changed since the last run, so rclone "
                    "stopped instead of copying that across. In a big folder that can mean ransomware rewrote everything "
                    "— open a few files first. If the change is right, approving copies it across once; what's "
                    "overwritten on the other side goes into a dated .backupmanager-kept folder, " + kept + ".")
        elif h["kind"] == "manychanged" and h.get("older"):
            what = (f"{job['source'] if h.get('side') == 1 else h['dest']} looks like an OLDER copy: {h['older']} files there are older than when "
                    "this sync last ran (their names are in the sync's log). A clone or a backup of the drive plugged in at its place looks like "
                    "this, and so does a folder put back from before. Approving makes the other side the same: its newer versions are replaced and "
                    "files this copy doesn't have are deleted there; both go into a dated .backupmanager-kept folder, " + kept + ". Wrong drive? "
                    "Cancel, plug in the right one and press ▶ Sync now.")
        elif h["kind"] == "manychanged":
            what = (f"{h.get('changed', '?')} of the {h.get('total', '?')} files one side of {job['source']} ⇄ "
                    f"{h['dest']} already had were changed or deleted since its list of the day — more than this sync "
                    "lets through on its own, so it stopped instead of copying that to the other side. Ransomware "
                    "encrypting files looks like this — open a few of them first (the sync's log names the side). If "
                    "the change is right (you reorganised, re-tagged or edited many files), approving copies it across "
                    "once; what's overwritten on the other side goes into a dated .backupmanager-kept folder, " + kept + ".")
        elif h["kind"] == "cutoff":
            what = (f"After a run that was cut off (a power cut?), {h['files']} file(s) differ between {job['source']} and {h['dest']} although their "
                    "date is the same, and nobody can tell from here which one is right (their names are in the sync's log). Best: open "
                    "them on both sides, and copy the good one over the other. Approving leaves them as they are, and the sync goes on.")
        elif h["kind"] == "join":
            what = (f"A two-way baseline of {job['source']} and {h['dest']} (its first sync, or one rebuilt after its "
                    "saved state was lost) found files that differ on the two sides (their names are in the sync's log). Nobody can tell from here which copy is the right one — "
                    "an old copy brought over from a USB stick has a fresh file time. Approving keeps the NEWER copy of "
                    "each (by file time) and puts the other aside in a dated .backupmanager-kept folder beside it, "
                    + (f"kept {kd} days" if kd else "kept until the next run") + ". Check the listed files first; not sure? copy the right versions into one side by hand, "
                    "then approve.")
        else:
            what = ("Many files were deleted (or a big folder renamed) on one side. Approving copies that to the other "
                    "side once. Where this rclone can, the files deleted there are kept in a dated folder "
                    "(.backupmanager-kept). Not what you meant? Cancel and choose ↩ bring them back.")

        def go() -> None:
            if job.get("trigger") == "cron-root" and not self._prime_sudo():
                return
            log_activity("Sync", f"Approved the held deletions of {job.get('label') or job['id']}", h["kind"])
            # (a mirror: no more than the number shown here; a two-way run has no count — -1 = approved, no cap)
            self.trigger_manual_sync(job, allow_deletes=h["n"] if "n" in h else -1, allow_dest=h.get("dest", ""), allow_changed=int(h.get("changed") or 0))
        self._confirm("🔀 Approve the two-way baseline?" if h["kind"] == "join" else
                      "⚡ Leave these files as they are?" if h["kind"] == "cutoff" else
                      "✏️ Approve copying every changed file?" if h["kind"] in ("allchanged", "manychanged", "mirrorchanged") else
                      "🗑 Approve the deletions?", what,
                      "Approve — Run It Once", go, variant="error")

    def _sync_emptied_back(self, job: dict) -> None:
        if job.get("trigger") == "cron-root" and not self._prime_sudo():
            return
        log_activity("Sync", f"Bringing back the files of {job.get('label') or job['id']}", "fresh two-way baseline")
        self.trigger_manual_sync(job, force_resync=True)
        self.set_status("↩ Bringing the files back from the other side (a fresh two-way baseline — nothing is deleted).")

    def _sync_saved(self, job: dict, ok: bool, msg: str, marker_errs: list[str], note: str, cron_warn: bool,
                    new: bool = False) -> None:
        save_state(self.state)
        self.refresh_all()
        self._check_sync_markers()
        if self.log_streaming:
            self.restart_log_stream()
        extra = ""
        if marker_errs:
            extra += " ⚠️ Couldn't create .sync marker(s): " + "; ".join(marker_errs)
        if cron_warn:
            extra += (" ⚠️ No cron daemon is running, so the schedule won't fire — start it with "
                      "'sudo systemctl enable --now cron' (or crond).")
        self.set_status((f"✅ Saved {job['id']}: {msg}" if ok else f"⚠️ {job['id']}: {msg}") + note + extra)
        if ok and job.get("trigger") == "realtime" and not job.get("paused"):
            self._verify_unit_started(sync_unit_name(job))
        if ok:
            self._job_markers("sync", job, after_save=True)   # a side without its .sync marker: say so now
        if ok and new:
            self.set_timer(2.0, lambda: self._size_check("sync", job))
        then = getattr(self, "_sync_saved_then", {}).pop(job["id"], None)
        if then:
            then(job, ok, msg + note + extra)
        # (a sync can stop and wait for an answer: with no alerts set up nobody would know. Asked once, like after a first backup)
        # (where THIS job's alerts go: one sending to no channel and none of the other services counts as nowhere)
        if ok and new and (job.get("alert") or "") != "off" and not os_alerts_go_to(self.state, job) and \
                not (self.state.get("notify") or {}).get("asked_sync"):
            self.state.setdefault("notify", {})["asked_sync"] = True
            save_state(self.state)
            self._ask_who_hears(f"✅ The sync '{job.get('label') or job['id']}' is set up. 🔔 Who should hear about it when it fails, or stops to ask you something?")

    # --- LOST / REPLACED .sync MARKERS ---
    def _open_lost_markers(self) -> None:
        n = len(marker_locations(self.state))
        if not n:
            self.notify("No sync or backup job uses a .sync marker yet.", title="Lost .sync markers")
            return
        self.set_status(f"🔍 Checking {n} .sync marker location(s) used by sync and backup jobs…")
        self.notify(f"Checking {n} location(s)… the list opens when done.", title="Lost .sync markers", timeout=4)
        self._lost_markers_worker()

    @work(thread=True, exclusive=True, group="sync-markers")
    def _lost_markers_worker(self) -> None:
        uses = marker_locations(self.state)
        mounts = self.state.get("mounts", [])
        locs = [loc for loc in uses if shutil.which("rclone") or not is_rclone_remote(loc)]

        def progress(done: int, total: int, loc: str) -> None:
            self.call_from_thread(self.set_status, f"🔍 Checking .sync markers… {done}/{total} ({loc})")

        checked = check_markers(locs, upgrade=True, progress=progress)
        items, states, overview = [], {}, []
        for loc in locs:
            st = checked[loc]
            used_by = uses[loc]
            states[loc] = st["state"]
            overview.append({"location": loc, "state": st["state"], "uses": used_by,
                             "note": "" if st["state"] in ("ok", "lost", "replaced", "missing")
                             else st["marker"].get("error", "")})
            if st["state"] not in ("lost", "replaced"):
                continue
            items.append({
                "location": loc, "state": st["state"], "uses": used_by,
                "why": marker_problem_text(st),
                "diag": marker_diagnostics(loc, mounts, st),
                "problem": unmounted_drive_problem(loc, mounts, st.get("pin")),
                "oneway": oneway_jobs_from(self.state, loc),
            })
        self.call_from_thread(self._lost_markers_found, items, states, overview)

    def _lost_markers_found(self, items: list[dict], states: dict, overview: list[dict]) -> None:
        self.sync_marker_cache = {**getattr(self, "sync_marker_cache", {}), **states}
        if self.current_view == "view-syncs":
            self._render_syncs_table()
        self.set_status(f"🚫 {len(items)} location(s) with a lost or replaced .sync marker." if items
                        else "✅ No lost or replaced .sync markers — every recorded marker is where it was.")

        def handle(chosen: list[tuple[str, bool]] | None) -> None:
            if chosen:
                self._reestablish_chosen(chosen)

        self.push_screen(LostMarkersModal(items, overview), handle)

    def _reestablish_chosen(self, chosen: list[tuple[str, bool]]) -> None:
        """The markers picked in the dialog, from both ways in. Root's own record of a marker, and a root job's baseline, need sudo."""
        locs = {loc for loc, _m in chosen}
        if any(root_pin_path(loc).exists() for loc in locs) or \
                any(j.get("mode") == "bisync" and j.get("trigger") == "cron-root"
                    and locs & {j["source"], *sync_dests(j)} for j in self.state.get("syncs", [])):
            self._prime_sudo()      # (refused: the marker is made, and what stays stopped is said)
        self.set_status(f"⏳ Making {len(chosen)} .sync marker(s)…")
        self._reestablish_worker(chosen)

    @work(thread=True, group="sync-save")
    def _reestablish_worker(self, chosen: list[tuple[str, bool]]) -> None:
        done, errs, baselines = [], [], 0
        for loc, allow_moved in chosen:
            try:
                if marker_status(loc)["state"] == "missing":       # never had one: make the first
                    ok, err = ensure_sync_marker(loc, self.state.get("mounts", []), create_folder=False)
                else:
                    ok, err = reestablish_marker(loc, self.state.get("mounts", []), allow_moved=allow_moved)
            except (OSError, subprocess.SubprocessError) as e:     # (your record couldn't be written: the others still go on)
                ok, err = False, str(e)
            if ok:
                done.append(loc)
                if err:
                    errs.append(f"{loc}: {err}")
                baselines += reset_bisync_baselines(self.state, loc, errs)
            else:
                errs.append(f"{loc}: {err}")
        self.call_from_thread(self._reestablished, done, errs, baselines)

    def _reestablished(self, done: list[str], errs: list[str], baselines: int) -> None:
        self.refresh_all()
        self._check_sync_markers()
        msg = f"✅ New .sync marker in: {', '.join(done)}" if done else "Nothing re-established"
        if baselines:
            msg += f"; {baselines} two-way job(s) will rebuild their baseline on the next run (nothing deleted)"
        if errs:
            msg += ". ⚠️ " + "; ".join(errs)
        self.set_status(msg + ".")

    def _create_sync_markers(self, jobs: list[dict], reapply: bool) -> None:
        if not jobs:
            self.set_status("No sync jobs yet.")
            return
        if reapply and any(j.get("trigger") == "cron-root" for j in jobs) and not self._prime_sudo():
            jobs = [j for j in jobs if j.get("trigger") != "cron-root"]
        self.set_status("🧷 Creating missing .sync markers…")
        self._sync_markers_create_worker(jobs, reapply)

    @work(thread=True, group="sync-save")
    def _sync_markers_create_worker(self, jobs: list[dict], reapply: bool) -> None:
        made, errs = [], []
        mounts = self.state.get("mounts", [])
        for loc in dict.fromkeys(loc for j in jobs for loc in [j["source"]] + sync_dests(j)):
            st = marker_status(loc, upgrade=True)["state"]
            if st == "ok":
                continue
            # Only folders that never had a marker, and only folders that already exist: this button
            # must not paper over a drive that dropped off.
            ok, err = ensure_sync_marker(loc, mounts, create_folder=False)
            (made if ok else errs).append(loc if ok else f"{loc}: {err}")
        if reapply:
            migrate_legacy_sync_setup(self.state)
            for j in jobs:
                ok, msg = apply_sync_job(self.state, j, dict(j))
                if not ok:
                    errs.append(f"{j['id']}: {msg}")
        self.call_from_thread(self._sync_markers_created, made, errs, reapply)

    def _sync_markers_created(self, made: list[str], errs: list[str], reapply: bool) -> None:
        save_state(self.state)
        self.refresh_all()
        self._check_sync_markers()
        msg = f"✅ Created {len(made)} .sync marker(s)" if made else "✅ Every side already had its .sync marker"
        if reapply:
            msg += "; regenerated every job's script and trigger"
        if errs:
            msg += ". ⚠️ " + "; ".join(errs)
        self.set_status(msg + ".")

    def _apply_sync_jobs_worker(self, pairs: list[tuple[dict, dict]], verb: str, errs: list[str] | None = None) -> None:
        """errs: what went wrong before this (other jobs), told with the result."""
        self.set_status(f"⏳ {verb} {len(pairs)} sync job(s)…")
        self._apply_sync_jobs_thread(pairs, verb, list(errs or []))

    @work(thread=True, group="sync-save")
    def _apply_sync_jobs_thread(self, pairs: list[tuple[dict, dict]], verb: str, errs: list[str]) -> None:
        for job, old in pairs:
            try:
                ok, msg = apply_sync_job(self.state, job, old)
            except OSError as e:      # (a full disk: the app ended, and the jobs after it weren't done)
                ok, msg = False, f"its files couldn't be written: {e.strerror or e}"
            if not ok:
                errs.append(f"{job['id']}: {msg}")
        self.call_from_thread(self._sync_jobs_applied, len(pairs), errs, verb)

    def _sync_jobs_applied(self, n: int, errs: list[str], verb: str) -> None:
        try:
            save_state(self.state)
        except OSError as e:
            errs = [*errs, f"the settings file can't be written: {e.strerror or e}"]
        self.refresh_all()
        if self.log_streaming:
            self.restart_log_stream()
        self.set_status(f"✅ {verb} {n} sync job(s)." if not errs else f"⚠️ {verb}: " + "; ".join(errs))

    @work(thread=True, group="verify-unit")
    def _verify_unit_started(self, unit: str) -> None:
        """A unit that fails right after starting: show the user why (from the journal)."""
        time.sleep(4)
        _, state = run_systemctl_user("is-active", unit)
        if state == "activating" and run_systemctl_user("show", "-p", "SubState", "--value", unit)[1].strip().startswith("auto-restart"):
            state = "failing, and tried again every few seconds"      # (that's "activating" for systemd too)
        if state in ("active", "activating"):
            return
        try:
            res = subprocess.run(["journalctl", "--user", "-u", unit, "-n", "40", "--no-pager", "-o", "cat"],
                                 capture_output=True, text=True, timeout=10)
            journal = res.stdout.strip() or res.stderr.strip()
        except Exception as e:
            journal = str(e)
        _, status = run_systemctl_user("status", "--no-pager", "-n", "0", unit)
        text = (f"{unit} is '{state or 'inactive'}' a few seconds after starting.\n\n"
                f"--- systemctl --user status ---\n{status}\n\n--- last journal lines ---\n{journal or '(none)'}")
        self.call_from_thread(lambda: self.push_screen(ResticSnapshotsModal(f"⚠️ {unit} didn't start", text)))

    def _startup_sync_and_mount_fixes(self) -> None:
        notes = migrate_legacy_sync_setup(self.state)
        renamed = fix_mount_unit_names(self.state)
        if renamed:
            notes.append("renamed mount unit(s): " + ", ".join(renamed))
        if notes:
            self.refresh_all()
            self.set_status("🔧 " + "; ".join(notes))

    def refresh_active_jobs_table(self) -> None:
        # Scanning /proc and querying each rclone's stats endpoint happens in a thread.
        self._active_jobs_worker()

    @work(thread=True, exclusive=True, group="active-jobs")
    def _active_jobs_worker(self) -> None:
        jobs = get_active_sync_jobs()
        self.call_from_thread(self._render_active_jobs, jobs)

    def _render_active_jobs(self, jobs: list[dict]) -> None:
        ajt = self.query_one("#active-jobs-table", DataTable)
        prev_row = ajt.cursor_row
        old = self.active_jobs or []
        pid = old[prev_row]["pid"] if prev_row is not None and 0 <= prev_row < len(old) else None
        self.active_jobs = jobs
        ended = pid if pid and pid not in [j["pid"] for j in jobs] else None   # (the chosen one ended by itself: "stop" mustn't take the one now in its row)
        ajt.clear()

        if not self.active_jobs:
            ajt.add_row("-", "No sync jobs currently running", "-", "-", "-", "-", "-", "Idle")
            return

        for job in self.active_jobs:
            ajt.add_row(
                str(job["pid"]),
                job["source"],
                job["dest"],
                job["progress"],
                job["speed"],
                job["eta"],
                job["elapsed"],
                job["activity"],
            )

        # (on the same sync, not the same line: one above it ended, and "stop" then stopped another)
        ajt.move_cursor(row=next((i for i, j in enumerate(jobs) if j["pid"] == pid), prev_row))     # (the table keeps it on a row)
        if ended:   # (and the one the cursor landed on instead: once you pick a sync yourself, "stop" stops that one, 2026-12-25;
            # read from the table: when the last row ended, the cursor moved up onto another sync by itself)
            self._active_ended = (ended, time.monotonic(), jobs[ajt.cursor_row]["pid"])

    @work
    async def stop_jobs_worker(self, jobs_to_stop: list[dict]) -> None:
        if not jobs_to_stop:
            self.set_status("No active sync jobs to stop.")
            return

        pids_str = ", ".join(str(j["pid"]) for j in jobs_to_stop)
        self.set_status(f"⏳ Sending safe SIGINT to sync job(s) PID {pids_str} (cleaning partial files)...")

        results = await asyncio.gather(
            *(safely_terminate_sync_job(j) for j in jobs_to_stop)
        )
        self.refresh_active_jobs_table()

        ok_count = sum(1 for ok, _ in results if ok)
        last_msg = results[-1][1] if results else ""
        if ok_count == len(results):
            self.set_status(f"✅ {last_msg}")
        else:
            self.set_status(f"⚠️ Stopped {ok_count}/{len(results)} jobs: {last_msg}")

    def _build_log_unit_options(self) -> list[tuple[str, str]]:
        options = [
            ("All Rclone & Backup Services", "ALL"),
        ]
        for j in self.state.get("syncs", []):
            if j.get("trigger") == "realtime":
                options.append((sync_unit_name(j), sync_unit_name(j)))
        for m in self.state["mounts"]:
            svc = m.get("unit_name") or f"rclone-mount-{m['name']}.service"
            options.append((svc, svc))
        for rj in self.state.get("restic_jobs", []):
            rsvc = f"restic-backup-{rj['name']}.service"
            options.append((rsvc, rsvc))
        for bj in self.state.get("backup_jobs", []):
            bsvc = f"{backup_unit_base(bj['engine'], bj['name'])}.service"
            options.append((bsvc, bsvc))
        return options

    def refresh_all(self) -> None:
        rt = self.query_one("#remotes-table", DataTable)
        rt.clear()
        self.remotes_list = get_rclone_remotes_detailed()
        for r in self.remotes_list:
            deps = find_remote_dependents(self.state, r["name"])
            usage_parts = []
            if deps["mounts"]:
                usage_parts.append(f"{len(deps['mounts'])} mount(s)")
            if deps["syncs"]:
                usage_parts.append(f"{len(deps['syncs'])} sync(s)")
            if deps["restic"]:
                usage_parts.append(f"{len(deps['restic'])} restic")
            if deps["backups"]:
                usage_parts.append(f"{len(deps['backups'])} kopia/tar")
            if deps["backrest"]:
                usage_parts.append(f"{len(deps['backrest'])} Backrest plan(s)")
            if deps["cfgbak"]:
                usage_parts.append(f"{len(deps['cfgbak'])} config backup(s)")
            usage_str = ", ".join(usage_parts) if usage_parts else "Unused"
            mark = remote_privacy_mark(self.state, r["name"].rstrip(":"), r["type"])
            rt.add_row(r["name"], f"{r['type']} {mark}".strip(), usage_str)
        self._show_remote_usage()

        mt = self.query_one("#mounts-table", DataTable)
        mt.clear()
        for m in self.state["mounts"]:
            svc = m.get("unit_name") or f"rclone-mount-{m['name']}.service"
            scope = m.get("scope", "user")
            if scope == "system":
                active_state = run_systemctl_system_status(svc)
                status_str = f"● {active_state} [sys]" if active_state == "active" else f"○ {active_state} [sys]"
            else:
                ok, active_state = run_systemctl_user("is-active", svc)
                status_str = f"● {active_state}" if ok else f"○ {active_state or 'inactive'}"

            ep_health, ep_detail = check_mount_point_health(m["mount_point"])
            findings = audit_mount_config(m)
            if ep_health == "stale":
                health_str = f"🛑 {ep_detail}"
            elif findings:
                health_str = f"⚠️ {len(findings)} suggestion(s)"
            else:
                health_str = "✅ Optimized"

            vfs_summary = f"{m.get('vfs_cache_mode', 'full')} / {m.get('cache_size', '10G')}"
            preset_id = m.get("preset") or detect_mount_preset(m)
            if preset_id in MOUNT_PRESETS:
                vfs_summary += " · " + MOUNT_PRESETS[preset_id]["label"].split(" — ")[0].split(" (")[0]
            mt.add_row(svc, m["remote"], m["mount_point"], vfs_summary, health_str, status_str)

        self._render_syncs_table()

        self._render_restic_table()

        self._update_sync_summary_label()

        # (r2-app-a-7: a backup or a saved sync ending calls this while you type here: a field you changed keeps what you typed until
        # you save — only one that still shows what was filled in last time takes the saved value)
        shown = self.__dict__.setdefault("_cfg_shown", {})
        for fid, kind, val in (("cfg-settle", Input, str(self.state.get("settle_seconds", 30))),
                               ("cfg-maxwait", Input, str(self.state.get("max_wait_seconds", 300))),
                               ("cfg-bisync-poll", Input, str(self.state.get("bisync_poll_seconds", 900))),
                               ("cfg-jobs", Input, str(self.state.get("max_concurrent_jobs", 4))),
                               ("cfg-autofix-mounts", Checkbox, bool(self.state.get("auto_fix_stale_mounts", True))),
                               ("cfg-scripts-dir", Input, str(sync_scripts_dir(self.state)))):
            w = self.query_one(f"#{fid}", kind)
            if fid not in shown or w.value == shown[fid]:
                w.value = shown[fid] = val

        select = self.query_one("#log-unit-select", Select)
        options = self._build_log_unit_options()
        valid_values = {val for _, val in options}
        if self.selected_log_unit not in valid_values:
            self.selected_log_unit = "ALL"
        def fill() -> None:
            select.set_options(options)
            select.value = self.selected_log_unit
        self._when_mounted(select, fill)   # (the Live Logs page may not be built yet)
        self.refresh_active_jobs_table()
        self.refresh_engine_tables()
        self._refresh_discovery_remotes()
        if self.current_view == "view-zfs":
            self.refresh_zfs_tables()
        elif self.current_view == "view-btrfs":
            self.refresh_btrfs_tables()

    # --- ONE-SHOT MANUAL SYNC & RESTIC WORKERS ---
    @work(group="sync-now")
    async def trigger_manual_sync(self, job: dict, force_resync: bool = False, allow_deletes: int = 0,
                                  allow_dest: str = "", allow_changed: int = 0, bring: tuple[int, str] | None = None, after=None) -> None:
        """bring: (side, stamp) — ↩ first make that side the same as the other. after(exit code or None): when it ended."""
        script = sync_run_script(self.state, job)

        def knows() -> bool:      # (a script from before 2026.12.15.4 would take it for an ordinary run)
            with contextlib.suppress(OSError):
                return "--bring-back" in script.read_text(errors="replace")
            return False
        if job.get("trigger") != "cron-root" and (not script.exists() or (bring and not knows())):
            ok, msg = await asyncio.to_thread(apply_sync_job, self.state, job, dict(job))
            save_state(self.state)
            if not ok:
                self.set_status(f"❌ Couldn't create the job's script: {msg}")
                if after:
                    after(None)
                return
            script = sync_run_script(self.state, job)
        cmd = [str(script)] + (["--bring-back", str(bring[0]), bring[1], allow_dest] if bring else
                               ["--resync"] if force_resync else
                               # (0 for the script is "no cap": none at all is said as such)
                               ["--allow-deletes", "none" if allow_deletes == 0 else str(max(0, int(allow_deletes))), allow_dest, str(allow_changed)]
                               if allow_deletes or allow_changed else [])
        root, unit = job.get("trigger") == "cron-root", ""
        if root:
            unit, cmd = root_sync_now_cmd(job, cmd)
        arrow = "<->" if job.get("mode") == "bisync" else "->"
        label = "Bisync --resync" if force_resync else f"Sync ({job.get('mode', 'oneway')})"
        where = f"{job['source']} {arrow} {job['dest']}"
        self.set_status(f"{label} running: {where} ...")
        try:
            # (its own process group: ⏹ Stop reaches everything it started — each destination runs in the
            # background inside the script — the way systemd stops a timer's run. Root's is a unit instead, and sudo
            # stays in this terminal's session: in a new one it doesn't find your password and refuses. A group of its
            # own there too: Ctrl+C at a password question ended the waiting sudo, and the run went on unseen)
            apart = {"start_new_session": True} if not root else \
                {"process_group": 0} if sys.version_info >= (3, 11) else {"preexec_fn": os.setpgrp}
            proc = await asyncio.create_subprocess_exec(      # (no keyboard: never a prompt on the app's screen)
                *cmd, stdin=asyncio.subprocess.DEVNULL, stdout=asyncio.subprocess.PIPE, stderr=asyncio.subprocess.PIPE,
                **apart)
            # (shown under ⚡ Running now and in 📈 progress like a backup — the owner, 2026-12-14)
            ms = self.__dict__.setdefault("_manual_syncs", {})
            sid = str(job["id"])
            self._stopped_units = getattr(self, "_stopped_units", set()) - {f"manual:{sid}"}
            if sid not in ms or ms[sid]["proc"].returncode is not None:   # (▶ twice: the first run stays listed)
                ms[sid] = {"proc": proc, "start": time.time(), "job": job, "root": root, "unit": unit}
            try:
                _, stderr = await proc.communicate()
            finally:
                if (ms.get(sid) or {}).get("proc") is proc:
                    ms.pop(sid, None)
            self.refresh_active_jobs_table()
            err = stderr.decode("utf-8", errors="replace").strip()
            if root and proc.returncode == 203 and not err:      # (systemd's own code: it couldn't start the script)
                err = f"root's script for it ({script.name}) isn't there or can't be started — open the sync and press Save"
            if proc.returncode == 0:
                self.set_status(f"✅ {label} finished: {where} — {sync_last_run(job).split('· ', 1)[-1]}")
                self._refresh_last_run_column()
            elif proc.returncode == 4:
                self.set_status("⏳ Not started: an earlier run of this job is still going (maybe one you stopped "
                                "the app during). Check ⚡ Active Running Sync Jobs below — stop it there if it's "
                                "stuck or syncing the wrong folder — then run it again.")
            elif proc.returncode == 15:      # (a chain of syncs after a power cut: the one before it goes first)
                self.set_status("⏳ Not started: " + (err.splitlines() or ["Skipped: another sync has to run first"])[-1].removeprefix("Skipped: "))
            elif proc.returncode == 12:
                self.set_status("⏳ Not started: another computer (or another sync) is syncing with the shared folder "
                                "right now — they take turns. Try again in a few minutes.")
            elif proc.returncode == 3:   # (3 is only ever the script's own "skipped": a tool's 3 becomes 103)
                why = (err.splitlines() or ["a .sync marker problem"])[0]
                if re.search(r"LOST|REPLACED|isn't the one recorded|is gone", err):
                    hint = "Check the drive / folder, then use ⚠️ Lost .sync Markers… to re-establish it."
                elif "couldn't check" in err:
                    hint = "The other side couldn't be reached — check the network, then run it again."
                else:
                    hint = "Use 🧷 Create Missing .sync Markers if that location is correct."
                self.set_status(f"🛑 Skipped — {why}. {hint}")
            else:
                hint = failure_hint(err + "\n" + sync_last_run(job))
                self.set_status(f"❌ {label} exited ({proc.returncode}): {(err.splitlines() or ['See Live Logs'])[-1]}"
                                + (f" — How to fix: {hint}" if hint else ""))
            if after:
                after(proc.returncode)
        except Exception as e:
            self.set_status(f"❌ Error launching sync: {e}")
            if after:
                after(None)

    def _left_alone(self, output: str, title: str) -> bool:
        """You chose not to start it while its repository was busy (or it was refused, with its own message): that's no failed run."""
        if output == "busy":
            self.set_status(f"Not started: {title}. Its repository was in use.")
        return output in ("busy", "refused")

    async def _run_backup_with_progress(self, title: str, cmd: list[str], env: dict, log_dir: Path, slug: str,
                                        restic: bool, job_key: str = "", repair_key: str = "", detach: bool = True,
                                        attach_dir: str = "") -> tuple[int, str]:
        """Run a backup script with a live progress window. (exit code, full output).
        detach: it runs as its own task (systemd unit + log), so it keeps going when backupmanager is closed and
        any copy of backupmanager can watch it. attach_dir: watch such a task that's already running."""
        repos: set[str] = set()
        # (a plan of root's knows no .sync marker that would stop it)
        plan = next((j for j in self.state.get("backrest_jobs", []) if job_key == f"br:{j['name']}"), None) if not attach_dir else None
        if plan and any(restore_overlap(n["places"], [os.path.realpath(p) for d in br_dests(plan) for p in br_live_paths(d)]) for n in kit_restore_left()):
            self._result(title, False, KIT_LEFT_TEXT)
            return 1, "refused"
        if not attach_dir:
            # ⛔ Something is already using this repository? Starting would only hit its lock — and unlocking
            # to get past it would break the running one.
            try:
                repos = await asyncio.to_thread(repos_of_command, self.state, cmd, env)
                busy = await asyncio.to_thread(repo_activity, self.state, repos) if repos else []
            except Exception:  # noqa: BLE001
                busy = []
            while busy:
                watch = next((b for b in busy if b.get("task") or b.get("unit")), None)
                opts = ([("👀 Watch the one that's running", "watch")] if watch else []) + [
                    ("⏳ Start this automatically when it's finished", "wait"),
                    ("⏹ Stop the running one (cleanly), then start this", "stop"),
                    ("▶ Start anyway (it will wait for — or fail on — the repository lock)", "anyway"),
                    ("✖ Don't start it", "no")]
                pick = await self.push_screen_wait(ActionMenuModal(opts, None, (
                    f"⛔ That repository is busy right now:\n{busy_text(busy)}\n\nStarting \"{title}\" now would "
                    "just hit its lock. Don't unlock it to get past — that breaks the one that's running.")))
                if pick == "watch":
                    if watch.get("task"):
                        self._attach_task(*watch["task"])
                    else:
                        self._watch_unit(watch["unit"])
                    return 1, "busy"
                if pick == "wait":
                    self.notify(f"\"{title}\" starts by itself as soon as the repository is free.",
                                title="⏳ Waiting", timeout=10)
                    while busy:
                        self.set_status(f"⏳ Waiting for the repository to be free before: {title}")
                        await asyncio.sleep(15)
                        busy = await asyncio.to_thread(repo_activity, self.state, repos)
                    self.set_status(f"▶ The repository is free — starting {title}.")
                    break
                if pick == "stop":
                    self.set_status("⏹ Stopping the running job…")
                    await asyncio.to_thread(stop_busy, self.state, busy)
                    for _ in range(12):
                        busy = await asyncio.to_thread(repo_activity, self.state, repos)
                        if not busy:
                            break
                        await asyncio.sleep(5)
                    if busy:
                        hard = await self.push_screen_wait(ActionMenuModal([
                            ("💥 Kill it (it's stuck) — a lock it leaves here is then cleared", "kill"),
                            ("✖ Leave it running and don't start this", "no")], None,
                            "It didn't stop within a minute:\n" + busy_text(busy)))
                        if hard != "kill":
                            return 1, "busy"
                        await asyncio.to_thread(stop_busy, self.state, busy, True)
                        await asyncio.sleep(2)
                        await asyncio.to_thread(self._unlock_after_kill, repos)
                    busy = []
                    break
                if pick == "anyway":
                    break
                return 1, "busy"
        run = {"title": title, "cancelled": False, "proc": None, "pct": None, "status": "Starting…", "tail": [],
               "job_key": job_key, "task_dir": attach_dir}

        def cancel() -> None:
            run["cancelled"] = True
            pr = run["proc"]
            if pr is not None and pr.returncode is None:
                if pr.pid:
                    threading.Thread(target=cancel_process_tree, args=(pr.pid,), daemon=True).start()
                elif run.get("task_dir"):
                    m = task_meta(run["task_dir"])
                    if m.get("unit"):
                        _run_quiet((["sudo", "-n", "systemctl"] if m.get("sudo") else ["systemctl", "--user"]) +
                                   ["stop", m["unit"]], timeout=30)

        run["cancel"] = cancel
        modal = BackupProgressModal(title, cancel)
        run["modal"] = modal
        self.push_screen(modal)
        self._running_jobs = [r for r in getattr(self, "_running_jobs", []) if r["proc"] is None or
                              r["proc"].returncode is None] + [run]
        start = time.time()
        if restic:
            env = {**env, "RESTIC_PROGRESS_FPS": "0.5"}  # restic prints progress lines even without a terminal
        out_lines: list[str] = []
        tdir = attach_dir
        if not tdir and detach:
            tdir = await asyncio.to_thread(task_start, title, cmd, env, {
                "slug": slug, "log_dir": str(log_dir), "restic": restic, "job_key": job_key,
                "repair_key": repair_key, "repos": sorted(repos)}) or ""
            run["task_dir"] = tdir
        if tdir:
            proc = TaskProc(tdir)
            start = proc.start
            m = task_meta(tdir)
            if not attach_dir and not m.get("sudo") and m.get("unit") and not getattr(self, "_linger_told", False) \
                    and getattr(self, "bm_session", {}).get("remote") and \
                    not Path(f"/var/lib/systemd/linger/{getpass_user()}").exists():
                self._linger_told = True
                self.notify("It keeps running if you close backupmanager — but logging out of every session on "
                            "this computer stops it. To keep tasks going after logout: loginctl enable-linger",
                            title="⏳ Runs in the background", timeout=20)
        else:
            try:
                proc = await asyncio.create_subprocess_exec(*cmd, stdout=asyncio.subprocess.PIPE,
                                                            stderr=asyncio.subprocess.STDOUT, env=env)
            except Exception as e:
                modal.finish(False, f"❌ Couldn't start: {e}")
                return 127, str(e)
            if detach:   # listed for other windows too (watch-only; it stops if this window closes)
                reg = task_register(title, {"slug": slug, "log_dir": str(log_dir), "restic": restic,
                                            "job_key": job_key, "repair_key": repair_key, "repos": sorted(repos)})
                if reg:
                    try:
                        (Path(reg) / "pid").write_text(str(proc.pid))
                    except OSError:
                        pass
                    run["task_dir"] = reg
        run["proc"] = proc
        run["start"] = start
        reg_log = None
        if not tdir and run.get("task_dir"):
            try:
                reg_log = open(Path(run["task_dir"]) / "log", "ab")
            except OSError:
                reg_log = None

        async def task_reader() -> None:   # a detached task: follow its log file
            pos, buf = 0, b""
            logf = Path(tdir) / "log"
            while True:
                data = b""
                try:
                    with open(logf, "rb") as fh:
                        fh.seek(pos)
                        data = fh.read()
                except OSError:
                    pass
                pos += len(data)
                if data:
                    buf += data
                    parts = re.split(rb"[\r\n]", buf)
                    buf = parts.pop()
                    out_lines.extend(p.decode("utf-8", "replace") for p in parts if p.strip())
                    del out_lines[:-5000]
                elif proc.returncode is not None:
                    break
                await asyncio.sleep(0.5)
            if buf.strip():
                out_lines.append(buf.decode("utf-8", "replace"))

        async def reader() -> None:
            assert proc.stdout is not None
            buf = b""
            while True:
                chunk = await proc.stdout.read(4096)
                if not chunk:
                    break
                if reg_log is not None:
                    try:
                        reg_log.write(chunk)
                        reg_log.flush()
                    except OSError:
                        pass
                buf += chunk
                parts = re.split(rb"[\r\n]", buf)
                buf = parts.pop()
                out_lines.extend(p.decode("utf-8", "replace") for p in parts if p.strip())
            if buf.strip():
                out_lines.append(buf.decode("utf-8", "replace"))

        task = asyncio.create_task(task_reader() if tdir else reader())
        log_path = None
        while not task.done():
            await asyncio.sleep(1.0)
            log_path = log_path or newest_log_since(log_dir, slug, start)
            tail = list(out_lines)
            if log_path:
                try:
                    with open(log_path, "rb") as fh:
                        fh.seek(max(0, log_path.stat().st_size - 16384))
                        tail = [ln for ln in fh.read().decode("utf-8", "replace").splitlines() if ln.strip()]
                except OSError:
                    pass
            pct = progress_percent(tail)
            elapsed = fmt_duration(int(time.time() - start))
            detail = progress_detail(tail)
            status = (f"{pct:.1f}% · {detail + ' · ' if detail else ''}running for {elapsed}" if pct is not None else
                      f"Running for {elapsed}" + (f" · {detail}" if detail else
                                                  " — waiting for the first progress report…"))
            if run["cancelled"]:
                status = f"⏹ Stopping… ({elapsed})"
            run.update(pct=pct, status=status, tail=tail)
            modal = run["modal"]
            if modal.is_attached:
                modal.set_progress(pct, status, tail)
            else:
                self.set_status(f"{title}: " + (f"{pct:.0f}%" if pct is not None else "running")
                                + f" · {elapsed} — press p to show progress")
        await task
        rc = await proc.wait()
        if reg_log is not None:
            try:
                reg_log.close()
                (Path(run["task_dir"]) / "rc").write_text(str(rc))
            except OSError:
                pass
        if restic and log_path:
            strip_progress_lines(log_path)
        elapsed = fmt_duration(int(time.time() - start))
        final_ok = (rc == 0 or (restic and rc == 3)) and not run["cancelled"]
        final_msg = (f"⏹ Cancelled after {elapsed}. " + ("The files it was writing may be there only half: restore them again, with "
                                                         "\"Replace them\"." if slug.startswith(RESTORE_SLUG + "-") and (
                                                             RESTORE_NOTES_DIR / f"{slug[len(RESTORE_SLUG) + 1:]}.json").exists() else
                                                         "Nothing half-finished is kept — the next run carries on.")
                     if run["cancelled"] else
                     f"✅ Finished in {elapsed}." if rc == 0 else
                     (f"⚠️ Finished in {elapsed}, but some files couldn't be read (see the log)." if restic and rc == 3
                      else f"❌ Failed after {elapsed} (exit code {rc}) — the last lines are above."))
        run["final"] = (final_ok, final_msg)
        modal = run["modal"]
        if modal.is_attached:
            key = repair_key or job_key
            modal.finish(final_ok, final_msg, fix=(lambda: self._open_job_key(key)) if key else None)
        else:
            self.set_status(f"{title}: {final_msg}")
        if run["cancelled"]:      # (whatever the stopped program ended with: a queue goes by this number)
            rc = 130
        if rc not in (0, 130) and not run["cancelled"] and (repair_key or job_key):
            self._offer_repair_from_output("\n".join(out_lines), repair_key or job_key)
        return rc, "\n".join(out_lines)

    def action_show_progress_for(self, run: dict) -> None:
        modal = BackupProgressModal(run["title"], run["cancel"])
        run["modal"] = modal
        self.push_screen(modal)
        self.call_after_refresh(lambda: modal.set_progress(run["pct"], run["status"], run["tail"]))

    def _foreign_tasks(self) -> list[tuple[str, dict]]:
        """Detached tasks this window isn't showing yet (started earlier, or by another backupmanager)."""
        mine = {r.get("task_dir") for r in getattr(self, "_running_jobs", []) if r.get("task_dir")}
        return [(d, m) for d, m in tasks_running() if d not in mine]

    @work(group="task-attach")
    async def _attach_task(self, d: str, m: dict) -> None:
        rc, _o = await self._run_backup_with_progress(m.get("title", "Task"), [], {}, Path(m.get("log_dir") or HOME),
                                                      m.get("slug", "no-log"), bool(m.get("restic")),
                                                      m.get("job_key", ""), m.get("repair_key", ""), attach_dir=d)
        self.set_status(f"{m.get('title', 'Task')}: " + ("✅ done." if rc == 0 else f"finished (exit {rc})."))

    def _tasks_badge(self) -> None:
        """Top bar, every page: how many backups / restores / repairs are running (any window)."""
        try:
            b = self.query_one("#btn-tasks-running", Button)
        except Exception:
            return
        try:
            n = len(self._all_running(getattr(self, "_badge_units", [])))
        except Exception:  # noqa: BLE001
            return
        b.label = f"⏳ {n} running — p" if n else "⏳"
        b.set_class(not n, "hidden")
        self._badge_units_worker()
        if HAND_EDIT_EVENTS and not isinstance(self.screen, ModalScreen):
            self._hand_edit_prompt(HAND_EDIT_EVENTS.pop(0))

    @work(thread=True, exclusive=True, group="badge-units")
    def _badge_units_worker(self) -> None:
        """Backups systemd started (their timers): counted in the badge without blocking the screen."""
        try:
            self._badge_units = running_backup_units(self.state)
        except Exception:  # noqa: BLE001
            self._badge_units = []

    def _tasks_notice(self) -> None:
        try:
            tasks_cleanup()
            fl = self._foreign_tasks()
        except Exception:  # noqa: BLE001
            return
        if fl:
            when = time.strftime("%H:%M", time.localtime(fl[0][1].get("start", 0)))
            self.notify(f"{fl[0][1].get('title', 'A task')} (started {when})"
                        + (f" and {len(fl) - 1} more" if len(fl) > 1 else "") + " — still running. Press p to watch.",
                        title="⏳ Still running", timeout=20)

    def toggle_favorite(self, view_id: str) -> bool:
        """Add / remove a page from ⭐ Favorites. Returns True when it's now a favorite."""
        favs = self.state.setdefault("favorites", [])
        if view_id in favs:
            favs.remove(view_id)
            now = False
        else:
            favs.append(view_id)
            now = True
        save_state(self.state)
        self._fav_button_refresh(self.current_view)
        return now

    def _fav_button_refresh(self, view_id: str) -> None:
        try:
            b = self.query_one("#btn-fav-toggle", Button)
        except Exception:  # noqa: BLE001
            return
        fav = view_id in self.state.get("favorites", [])
        b.label = "★" if fav else "☆"
        with contextlib.suppress(Exception):
                b.tooltip = ("★ In Favorites — click to remove" if fav else
                         "☆ Add this page to ⭐ Favorites (top of the menu)")

    def action_toggle_fav_page(self) -> None:
        v = self._menu_view(self.current_view or "view-home")   # (an add-on's page: that add-on's entry)
        now = self.toggle_favorite(v)
        self.set_status(("⭐ Added to Favorites (top of the menu)." if now else "Removed from Favorites."))

    def _all_running(self, units: list | None = None) -> list[tuple[str, float, str, object]]:
        """Everything running now, any window: (title, started, detail, open-its-progress function)."""
        out = []
        for r in getattr(self, "_running_jobs", []):
            if r.get("proc") is None or r["proc"].returncode is not None:
                continue
            pct = f"{r['pct']:.0f}% · " if isinstance(r.get("pct"), (int, float)) else ""
            out.append((r["title"], r.get("start") or time.time(), f"{pct}this window",
                        (lambda r=r: None if r["modal"].is_attached else self.action_show_progress_for(r))))
        for d, m in self._foreign_tasks():
            out.append((m.get("title", "Task"), m.get("start") or 0, "started earlier / another window",
                        (lambda d=d, m=m: self._attach_task(d, m))))
        if units is None:
            try:
                units = running_backup_units(self.state)
            except Exception:  # noqa: BLE001
                units = []
        for u in units + self._manual_sync_units():
            out.append((u["label"], u.get("since") or 0, "this window" if u.get("manual") else "started by its timer",
                        (lambda u=u: self._watch_unit(u))))
        return sorted(out, key=lambda x: x[1])

    def _manual_sync_units(self) -> list[dict]:
        """Syncs started with ▶ here (not by systemd): listed like the running units."""
        out = []
        for sid, m in list(getattr(self, "_manual_syncs", {}).items()):
            if m["proc"].returncode is None:
                j = m["job"]
                out.append({"kind": "sync", "label": f"sync '{j.get('label') or sid}'", "slug": "", "log_dir": None,
                            "restic": False, "sync_id": sid, "tool": j.get("tool", "rclone"), "since": m["start"],
                            "manual": True, "unit": "", "system": False})
        return out

    def action_show_progress(self) -> None:
        """Pick any running backup / restore / repair and open its live progress."""
        allr = self._all_running()
        if not allr:
            self.set_status("Nothing is running right now.")
            return
        if len(allr) == 1:
            allr[0][3]()
            return

        def since(t: float) -> str:
            m = max(0, int((time.time() - t) / 60)) if t else 0
            return f"{m // 60}h {m % 60:02d}m" if m >= 60 else f"{m} min"
        self._menu_fns(f"⏳ {len(allr)} running now — pick one to watch", [
            (f"{title}   ·   running {since(t)}   ·   {detail}", fn) for title, t, detail, fn in allr])

    @work(group="restic-action")
    async def run_restic_action_worker(self, job: dict, mode: str = "backup", repo_index: int = 1) -> None:
        if not shutil.which("restic"):
            self.check_utility_dependencies("view-restic", silent_if_ok=False)
            return

        slug = job["name"]
        script_path = SCRIPTS_DIR / f"restic-backup-{slug}.sh"
        if not script_path.exists():
            generate_restic_backup_files(job, self.state)

        cmd = [str(script_path)]
        if mode == "snapshots":
            cmd.append("--snapshots")
            self.set_status(f"⏳ Fetching Restic snapshots for '{slug}'...")
        elif mode == "prune":
            cmd.append("--prune-only")
            self.set_status(f"⏳ Running Restic forget & prune for '{slug}'...")
        else:
            self.set_status(f"⏳ Running Restic backup '{slug}' ({job['source']} → {job['repo']})...")

        try:
            if mode == "backup":
                rc, output = await self._run_backup_with_progress(
                    f"💾 Restic backup — {slug}", cmd, {**os.environ, "REPO_INDEX": str(repo_index), "BM_MANUAL": "1"},
                    RESTIC_LOGS_DIR, slug, restic=True, job_key=f"restic:{slug}")
                self.refresh_all()
                if self._left_alone(output, slug):
                    return
                self.set_status(f"✅ Restic backup completed for '{slug}'." if rc in (0, 3) else
                                f"❌ Restic backup failed for '{slug}' (exit {rc}) — see the progress window / Live Logs.")
                return
            proc = await asyncio.create_subprocess_exec(
                *cmd,
                stdout=asyncio.subprocess.PIPE,
                stderr=asyncio.subprocess.STDOUT,
                env={**os.environ, "REPO_INDEX": str(repo_index), "BM_UNLOCK": "1"},  # prune: stale locks only
            )
            stdout, _ = await proc.communicate()
            output = stdout.decode("utf-8", errors="replace").strip()
            self.refresh_all()
            if mode == "snapshots":
                self.push_screen(
                    ResticSnapshotsModal(f"Restic Snapshots — {slug}", output or "No snapshots found in repository yet.")
                )
                self.set_status(f"Loaded snapshots for '{slug}'.")
            elif proc.returncode == 0:
                self.set_status(f"✅ Restic {mode} completed for '{slug}'.")
            else:
                last_line = output.splitlines()[-1] if output else f"Exit code {proc.returncode}"
                self.set_status(f"❌ Restic {mode} failed for '{slug}': {last_line}")
                self._offer_repair_from_output(output, f"restic:{slug}")
        except Exception as e:
            self.set_status(f"❌ Error running Restic {mode}: {e}")

