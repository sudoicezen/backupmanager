    # =========================================================================================
    # --- RSYNC: sync & copy jobs (same job system as rclone syncs: triggers, markers, logs) ---
    # =========================================================================================
    def _compose_rsync_pane(self) -> ComposeResult:
        with LazyPane(id="view-rsync", classes="view-pane"):
            yield Label("rsync copies between folders on this computer, other disks and SSH hosts (user@host:/path). "
                        "Jobs run manually, on a schedule or in real time, with the same .sync safety markers and "
                        "logs as rclone jobs — they also appear on Real-Time Sync & Jobs. Press F1 for rclone vs rsync.",
                        classes="hint")
            with Horizontal(classes="toolbar"):
                yield Button("➕ New rsync Job…", variant="success", id="btn-rs-add")
                yield Button("✏️ Edit…", variant="primary", id="btn-rs-edit")
                yield Button("🧪 Preview (dry run)", id="btn-rs-preview")
                yield Button("▶ Run Now", variant="primary", id="btn-rs-run")
                yield Button("🗑 Remove", variant="error", id="btn-rs-del")
                yield Button("🧷 .sync Markers of the Job…", id="btn-rs-markers")
                yield Button("↩ Bring Back a Removed Job…", id="btn-trash-open-rsync")
                yield Button("🔄 Refresh", id="btn-rs-refresh")
            yield DataTable(id="rs-table")

    def _rsync_jobs(self) -> list[dict]:
        return [j for j in self.state.get("syncs", []) if j.get("tool") == "rsync"]

    def refresh_rsync_page(self) -> None:
        t = self.query_one("#rs-table", DataTable)
        prev = t.cursor_row
        t.clear()
        jobs = self._rsync_jobs()
        for j in jobs:
            runs = SYNC_TRIGGER_SHORT.get(j.get("trigger", "manual"), "▶️ Manual")
            if j.get("trigger", "").startswith("cron-"):
                runs += f" {j.get('schedule', '')}"
            t.add_row(j.get("label") or j["id"], "→ mirror (--delete)" if j.get("mode", "oneway") == "oneway"
                      else "⇢ copy (never deletes)", j["source"], j["dest"], runs, sync_job_status(j),
                      sync_last_run(j), self._marker_cell(j))
        if not jobs:
            t.add_row("No rsync jobs yet", "", "", "", "Press ➕ New rsync Job…", "", "", "")
        if prev is not None and 0 <= prev < len(jobs):
            t.move_cursor(row=prev)

    def _rs_selected(self) -> dict | None:
        t = self.query_one("#rs-table", DataTable)
        jobs = self._rsync_jobs()
        if jobs and t.cursor_row is not None and 0 <= t.cursor_row < len(jobs):
            return jobs[t.cursor_row]
        self.set_status("Select an rsync job first.")
        return None

    @work(thread=True, group="wipe")
    def _wipe_measure_worker(self, job: dict, sides: list[str]) -> None:
        info = {}
        for loc in sides:
            info[loc] = {"size": remote_size_text(loc), "problem": wipe_target_problem(loc),
                         "others": other_users_of_location(self.state, loc, job)}
        self.call_from_thread(self._wipe_dialog, job, info)

    def _wipe_dialog(self, job: dict, info: dict) -> None:
        name = job.get("label") or job["id"]
        fields = [{"kind": "note", "value":
                   "[bold red]⚠️ PERMANENT: this deletes the files at the remote side(s) you tick below — the copy on "
                   "the cloud service / SSH host. It can't be undone (some cloud services keep deleted files in "
                   "their own trash for a while; most don't). Local folders are never touched.[/bold red]"},
                  {"kind": "note", "value": f"Job: [bold]{name}[/bold]  ({job['source']} → {job['dest']}). It's stopped "
                                            "and removed first so nothing syncs back while the wipe runs."}]
        wipeable = []
        for i, (loc, d) in enumerate(info.items()):
            if d["problem"]:
                fields.append({"kind": "note", "value": f"⛔ {loc} — {d['problem']}"})
                continue
            fields.append({"kind": "checkbox", "id": f"w{i}", "label": f"Wipe {loc}  ({d['size']})", "value": False})
            if d["others"]:
                fields.append({"kind": "note", "value": "[yellow]   Also used by: " + "; ".join(d["others"])
                                                        + " — they'll lose their data too.[/yellow]"})
            wipeable.append((i, loc))
        if not wipeable:
            self._show_text("Nothing safe to wipe", "\n".join(f"{loc}: {d['problem']}" for loc, d in info.items()))
            return
        fields.append({"kind": "input", "id": "confirm", "label": f"Type the job name to confirm — {name}:"})

        def validate(v):
            if not any(v.get(f"w{i}") for i, _ in wipeable):
                return "Tick at least one location to wipe (or use '- Remove Job', which deletes nothing)."
            if v["confirm"].strip() != name:
                return f"Type the job name exactly: {name}"
            return None

        def go(v):
            if not v:
                self.set_status("Nothing was removed or wiped.")
                return
            targets = [loc for i, loc in wipeable if v.get(f"w{i}")]
            if job.get("trigger") == "cron-root" and not self._prime_sudo():
                self.set_status("Removing a root-scheduled job needs sudo; nothing was changed.")
                return
            ok_t, notes = take_down_sync_job(self.state, job)
            if not ok_t:   # (root would keep running it: kept listed, nothing wiped)
                self._result(f"Remove job '{name}'", False, "Root's schedule for it couldn't be taken down, so it "
                             "stays listed and nothing was wiped:\n" + "\n".join(notes))
                return
            save_state(self.state)
            if any(n.startswith(SYNC_STILL_RUNS) for n in notes):      # (it would put files back while they're wiped)
                self.refresh_all()
                self._result(f"Remove job '{name}'", False, "The job is removed, but nothing was wiped: a run of it that's still going "
                             "didn't stop, and would copy files back. Wait until it has ended (⚡ Active Running Sync Jobs), then bring "
                             "the job back from ♻ Deleted and try again.\n" + "\n".join(notes))
                return
            steps = [wipe_command(loc) for loc in targets]
            ok = self._run_terminal_steps(steps, f"🧨 Wiping {len(targets)} remote location(s) of job '{name}' "
                                                 "(the job is already removed)…")
            for loc in targets:
                forget_pin(loc)
            self.refresh_all()
            self.set_status((f"🧨 Removed job '{name}' and wiped: {', '.join(targets)}." if ok else
                             f"⚠️ Job '{name}' removed, but wiping stopped early — see the terminal output.")
                            + (f" ({'; '.join(notes)})" if notes else ""))

        self.push_screen(FormModal("🧨 Remove job & wipe remote", fields, "Remove & Wipe", "error", validate), go)

    def _confirm_remove_sync_job(self, job: dict) -> None:
        def go() -> None:
            if job.get("trigger") == "cron-root" and not self._prime_sudo():
                self.set_status("Removing a root-scheduled job needs sudo.")
                return
            ok_t, notes = take_down_sync_job(self.state, job)
            if not ok_t:   # (root would keep running it: kept listed, to try again)
                self._result(f"Remove sync job {job['id']}", False, "Root's schedule for it couldn't be taken "
                             "down, so it stays listed — try again:\n" + "\n".join(notes))
                return
            save_state(self.state)
            self.refresh_all()
            if self.current_view == "view-rsync":
                self.refresh_rsync_page()
            if self.log_streaming:
                self.restart_log_stream()
            self.set_status(f"Removed sync job {job['id']}" + (f" ({'; '.join(notes)})" if notes else "")
                            + ". The .sync markers and your files were left alone.")
            self._sync_kept_offer(job, "the job was removed")

        self._confirm("Remove sync job?", f"Remove [bold]{job.get('label') or job['id']}[/bold]\n"
                      f"{job['source']} → {job['dest']}\n\nIts script, service and cron entry are "
                      "removed, and a run that's going on is stopped. No files are deleted on either side (if it kept copies of files it deleted or replaced, "
                      "you're asked about those next).", "Remove", go, footer=AGREE_RESTORABLE)

    def _rsync_preview(self, job: dict) -> None:
        # (the job's own leave-alones, from the same list its run uses — never "would be deleted" for what the run
        # keeps; drives mounted inside are found only when it runs)
        opts = ["-a", "--dry-run", "--itemize-changes", "--human-readable", "--stats", *rsync_job_excludes(job)]
        if " " in job.get("source", "") + job.get("dest", ""):
            opts.append("-s")
        if job.get("mode", "oneway") == "oneway":
            opts.append("--delete")
        if job.get("keep_extra"):
            opts += ["-H", "-A", "-X"]
        with self.suspend():
            print(f"\n🧪 Dry run of '{job.get('label') or job['id']}' — nothing is changed.\n"
                  "   >f = file would be sent   cd = folder created   *deleting = would be DELETED at the destination\n")
            for d in sync_dests(job):
                # (as its run does: a FAT / exFAT drive keeps times in 2-second steps, so every file looked changed here)
                fat = _run_quiet(["stat", "-f", "-c", "%T", d], timeout=10)[1].strip() in ("msdos", "vfat", "exfat", "fat")
                cmd = ["rsync", *opts, *(["--modify-window=1"] if fat else []), "-e", "ssh -o ConnectTimeout=15", job["source"].rstrip("/") + "/",
                       d.rstrip("/") + "/"]
                print(f">>> {shlex.join(cmd)}\n", flush=True)
                try:
                    if subprocess.run(cmd).returncode in (20, 130, -signal.SIGINT):     # (Ctrl+C: not the next destination either)
                        print("\n⏹ Stopped.")
                        break
                except OSError as e:
                    print(f"!!! {e}")
            self._wait_enter()

    def _handle_rsync_button(self, bid: str) -> bool:
        if not bid.startswith("btn-rs-"):
            return False
        if bid == "btn-rs-refresh":
            self.refresh_rsync_page()
        elif bid == "btn-rs-add":
            self._open_sync_editor(prefill={"tool": "rsync", "mode": "oneway"})
        else:
            job = self._rs_selected()
            if not job:
                return True
            if bid == "btn-rs-edit":
                self._open_sync_editor(existing=job)
            elif bid == "btn-rs-preview":
                self._rsync_preview(job)
            elif bid == "btn-rs-run":
                if job.get("trigger") == "cron-root" and not self._prime_sudo():
                    return True
                self.trigger_manual_sync(job, force_resync=False)
            elif bid == "btn-rs-del":
                self._confirm_remove_sync_job(job)
            elif bid == "btn-rs-markers":
                self._job_markers("sync", job)
        return True

    # =========================================================================================
    # --- OS ERROR ALERTS (Discord) ---
    # =========================================================================================
    def _compose_osalerts_pane(self) -> ComposeResult:
        cfg = os_alerts_settings(self.state)
        with LazyPane(id="view-osalerts", classes="view-pane"):
            yield Label("Sends a Discord message when the operating system reports problems: new errors in the system "
                        "log, services that fail, disks filling up, unhealthy ZFS pools. Checked by a small timer; "
                        "each problem is reported once.", classes="hint")
            yield Label("", id="osa-status")
            yield Checkbox("Turn on OS error alerts", value=cfg["enabled"], id="osa-enabled")
            with Horizontal(classes="form-row"):
                with Vertical(classes="form-col"):
                    yield Label("Check every:")
                    yield Select([("5 minutes", "5"), ("15 minutes", "15"), ("30 minutes", "30"), ("1 hour", "60")],
                                 value=str(cfg["interval"]), allow_blank=False, id="osa-interval")
                with Vertical(classes="form-col"):
                    yield Label("Warn when a disk is this full (%, 0 = off):")
                    yield Input(value=str(cfg["disk_pct"]), id="osa-disk")
            yield Checkbox("New errors in the system log (journal, priority 'err' and worse)", value=cfg["journal"],
                           id="osa-journal")
            yield Checkbox("Services that fail (system and your user services)", value=cfg["failed_units"],
                           id="osa-units")
            yield Checkbox("ZFS pools that aren't healthy", value=cfg["zfs"], id="osa-zfs")
            yield Label("Ignore log lines containing (comma separated, e.g. bluetooth, ACPI Error):")
            yield Input(value=cfg["ignore"], id="osa-ignore")
            af = alert_fields(self.state, cfg, "these alerts")
            yield Label(af[0]["label"])
            yield Select(af[0]["options"], value=af[0]["value"], allow_blank=False, id="osa-alert")
            yield Checkbox("Also send to email / ntfy / other services (set up on the Notifications page)",
                           value=af[1]["value"], id="osa-extras")
            with Horizontal(classes="toolbar"):
                yield Button("💾 Save & Apply", variant="success", id="btn-osa-save")
                yield Button("🔍 Check Now (preview)", id="btn-osa-preview")
                yield Button("📨 Send Test Message", id="btn-osa-test")

    def refresh_osalerts_page(self) -> None:
        cfg = os_alerts_settings(self.state)
        active = run_systemctl_user("is-active", f"{OS_ALERTS_UNIT}.timer")[1].strip() == "active"
        parts = [f"Timer: {'[green]running[/green]' if active else '[yellow]off[/yellow]'}"]
        others = [x for x in os_alerts_go_to(self.state, cfg) if not x.startswith("Discord")]
        sel = self.query_one("#osa-alert", Select)
        af = alert_fields(self.state, cfg)[0]
        self._when_mounted(sel, lambda: (sel.set_options(af["options"]), setattr(sel, "value", af["value"])))
        if not job_channel(self.state, cfg):
            parts.append(f"sent to: {', '.join(others)}" if others else
                         "[yellow]nowhere to send them yet — set up a webhook under 🔔 Notifications[/yellow]")
        elif others:
            parts.append(f"also sent to: {', '.join(others)}")
        if cfg["journal"] and not journal_readable():
            parts.append("[yellow]your user can't read the system log — run "
                         "`sudo usermod -aG systemd-journal $USER`, then log out and back in[/yellow]")
        self.query_one("#osa-status", Label).update(" · ".join(parts))

    def _osa_collect(self) -> dict | None:
        disk = self.query_one("#osa-disk", Input).value.strip() or "0"
        if not disk.isdecimal() or not 0 <= int(disk) <= 100:
            self.set_status("Disk threshold must be a number from 0 to 100.")
            return None
        return {"enabled": self.query_one("#osa-enabled", Checkbox).value,
                "interval": int(str(self.query_one("#osa-interval", Select).value)),
                "journal": self.query_one("#osa-journal", Checkbox).value,
                "failed_units": self.query_one("#osa-units", Checkbox).value,
                "disk_pct": int(disk), "zfs": self.query_one("#osa-zfs", Checkbox).value,
                "ignore": self.query_one("#osa-ignore", Input).value.strip(),
                "alert": str(self.query_one("#osa-alert", Select).value),
                "alert_extras": self.query_one("#osa-extras", Checkbox).value}

    def _handle_osalerts_button(self, bid: str) -> bool:
        if not bid.startswith("btn-osa-"):
            return False
        cfg = self._osa_collect()
        if cfg is None:
            return True
        if bid == "btn-osa-save":
            self.state["os_alerts"] = cfg
            save_state(self.state)
            ok, msg = apply_os_alerts(self.state)
            self.set_status(("✅ " if ok else "⚠️ ") + msg)
            self.refresh_osalerts_page()
        elif bid in ("btn-osa-preview", "btn-osa-test"):
            to = os_alerts_go_to(self.state, cfg)
            if bid == "btn-osa-test" and not to:
                self.set_status("Nowhere to send it yet: set up a Discord webhook, ntfy, Gotify or email under 🔔 Notifications first.")
                return True
            # (on / off and how often only count with 💾 Save, which sets the timer: "on" was saved here and nothing ever ran)
            kept = os_alerts_settings(self.state)
            cfg.update(enabled=kept["enabled"], interval=kept["interval"])
            self.state["os_alerts"] = cfg
            save_state(self.state)
            write_os_alerts_script(self.state)
            arg = "--dry-run" if bid == "btn-osa-preview" else "--test"
            rc, out = _run_quiet([str(OS_ALERTS_SCRIPT), arg], timeout=60)
            if bid == "btn-osa-preview":
                self._show_text("What would be reported right now", out.strip() or "Nothing to report.")
            else:
                self.set_status(f"📨 Test message sent — check {', '.join(to)}." if rc == 0 else
                                f"⚠️ Sending failed (exit {rc}): {out.strip()[-200:]}")
        return True

    # =========================================================================================
    # --- PROGRAMS: everything backupmanager uses — missing, old or fine; tick some, one button ---
    # =========================================================================================
    def _compose_syscheck_pane(self) -> ComposeResult:
        with LazyPane(id="view-syscheck", classes="view-pane"):
            yield Label("The programs backupmanager works with. What needs you is at the top. Tick one or more (Space, or click the box), "
                        "then press the green button: missing ones are installed, old ones updated. You see every command first.",
                        classes="hint")
            yield Label("", id="prog-status")
            with Horizontal(classes="toolbar"):
                yield Button("⬇ Install / Update Ticked…", variant="success", id="btn-prog-go")
                yield Button("☑ Tick What's Safe", id="btn-prog-safe")
                yield Button("☐ Untick All", id="btn-prog-none")
                yield Button("🔄 Check Again", id="btn-prog-check")
                yield Checkbox("Show programs I don't need", value=False, id="prog-all")
            yield TickTable(id="prog-table")
            yield Checkbox("Look for new versions when backupmanager starts (at most once a day)",
                           value=bool(self.state.get("tool_update_check", True)), id="tu-auto")

    def _dep_users(self) -> dict[str, list[str]]:
        users: dict[str, list[str]] = {}
        for view_id, ids in VIEW_TO_DEPS.items():
            for d in ids:
                users.setdefault(d, []).append(self._view_label(view_id))
        # Tools needed by one action rather than a whole page.
        for d, what in {"cifs": "fstab: SMB mounts", "nfs-client": "fstab: NFS mounts",
                        "smbclient": "fstab: listing a server's SMB shares", "cron": "scheduled sync jobs",
                        "inotifywait": "real-time sync jobs", "clipboard": "Copy buttons",
                        "gpg": "encrypted tar archives & config backups", "zstd": "tar archives (zstd)",
                        "xz": "tar archives (xz)", "gzip": "tar archives (gzip)"}.items():
            users.setdefault(d, []).append(what)
        return users

    def _programs_needed(self) -> set[str]:
        """The programs your own jobs, mounts and turned-on pages use (and what the app itself can't do without)."""
        st, need = self.state, set(STARTUP_DEPS)
        syncs = st.get("syncs", [])
        for used, view in ((syncs, "view-syncs"), (st.get("mounts"), "view-mounts"), (st.get("restic_jobs"), "view-restic"),
                           (st.get("backrest_jobs"), "view-restic"), (st.get("cfgbak_jobs"), "view-cfgbak")):
            if used:
                need.update(self._deps_for_view(view))
        if syncs and all(j.get("tool") == "rsync" for j in syncs) and not st.get("mounts"):
            need.discard("rclone")
        for j in st.get("backup_jobs", []):
            need.update(self._deps_for_view(f"view-{j.get('engine')}"))
        return need

    def refresh_syscheck_page(self) -> None:
        scan = scan_dependencies([d["id"] for d in DEPENDENCIES])
        rep = getattr(self, "tool_report", None)
        rows = program_rows(scan, rep, self._programs_needed(), self._dep_users())
        if not hasattr(self, "prog_ticked"):
            self.prog_ticked = set()
        self.prog_ticked &= {r["id"] for r in rows if r["do"]}      # (what's done meanwhile isn't ticked any more)
        show_all = self.query_one("#prog-all", Checkbox).value
        self.prog_rows = [r for r in rows if show_all or r["rank"] < 3 or r["id"] in self.prog_ticked]
        t = self.query_one("#prog-table", DataTable)
        at = t.cursor_row
        t.clear()
        for r in self.prog_rows:
            t.add_row("☑" if r["id"] in self.prog_ticked else "☐" if r["do"] else " ", r["label"], r["status"], r["version"], r["for"])
        if at is not None and 0 <= at < t.row_count:
            t.move_cursor(row=at)
        todo = [r for r in rows if r["rank"] < 2 and r["status"][0] != "⛔"]
        busy = getattr(self, "tool_checking", False)
        line = (f"⏳ {getattr(self, 'tool_progress', 'Looking for new versions…')}" if busy else
                "Versions not looked up yet: press 🔄 Check Again." if not rep else
                f"Checked {time.strftime('%Y-%m-%d %H:%M', time.localtime(rep['checked']))}.")
        line = (f"[bold]{len(todo)} program(s) need you.[/bold] " if todo else "[green]✅ Everything you use is here.[/green] ") + line
        hidden = sum(1 for r in rows if r["rank"] == 3) if not show_all else 0
        if hidden:
            line += f" {hidden} more you don't need are hidden."
        self._core_env_problems = None
        if env := list(dict.fromkeys(check_runtime_environment(None))):
            line += f"\n[yellow]⚠️ {len(env)} warning(s) about this computer: see 🩺 Setup Doctor.[/yellow]"
        age = (rep or {}).get("lists_age")
        if age is not None and age > 3 * 86400 and rep["pm"] in ("apt", "dnf"):
            line += f"\n[yellow]Your system's package lists are {int(age // 86400)} days old. 🔄 Check Again can refresh them.[/yellow]"
        self.query_one("#prog-status", Label).update(line)
        self._prog_button()
        self.query_one("#btn-prog-check", Button).disabled = busy

    def _prog_button(self) -> None:
        n = len(getattr(self, "prog_ticked", ()))
        b = self.query_one("#btn-prog-go", Button)
        b.label, b.disabled = (f"⬇ Install / Update Ticked ({n})…" if n else "⬇ Install / Update Ticked…"), not n

    def _prog_row(self) -> dict | None:
        rows, at = getattr(self, "prog_rows", []), self.query_one("#prog-table", DataTable).cursor_row
        return rows[at] if at is not None and 0 <= at < len(rows) else None

    def _prog_tick(self) -> None:
        r = self._prog_row()
        if not r:
            return
        if not r["do"]:
            self.set_status(f"Nothing to do for {r['label']}: {r['status']}")
            return
        self.prog_ticked ^= {r["id"]}
        t = self.query_one("#prog-table", DataTable)
        t.update_cell_at(Coordinate(t.cursor_row, 0), "☑" if r["id"] in self.prog_ticked else "☐")
        self._prog_button()

    def _prog_details(self, r: dict) -> None:
        d, users = r["dep"], self._dep_users().get(r["id"], [])
        dep = DEPENDENCY_BY_ID.get(r["id"], {})
        L = [f"{r['label']}: {r['status']}", "", dep.get("purpose", ""), "",
             "Your own jobs use it." if r["needed"] else "None of your jobs use it."]
        if users:
            L.append(f"Used by: {', '.join(users)}")
        L += [f"Package: {d.get('package') or '—'}", *([d["pm_note"]] if d.get("pm_note") else [])]
        if r["tool"]:
            L += ["", self._tu_notes_text(r["tool"])]
        self._show_text(f"📦 {r['label']}", "\n".join(L))

    def _prog_row_menu(self) -> list:
        r = self._prog_row()
        if not r:
            return []
        items = [("📋 Details & warnings", lambda: self._prog_details(r))]
        if r["do"]:
            items.insert(0, (f"⬇ {'Install' if r['do'] == 'install' else 'Update'} only {r['label']}…", lambda: self._prog_go([r])))
            items.insert(1, ("☐ Untick" if r["id"] in self.prog_ticked else "☑ Tick", self._prog_tick))
        return items

    def _prog_go(self, rows: list[dict]) -> None:
        """Install what's missing and update what's old among ROWS: every command is shown first."""
        rep = getattr(self, "tool_report", None)
        pm, _ = detect_package_manager()
        steps, notes = program_plan(rows, rep, distro_family(), pm)
        if not steps:
            self._show_text("Nothing can be installed from here", "\n\n".join(notes) or "There's nothing to do for these.")
            return
        new, old = [r["label"] for r in rows if r["do"] == "install"], [r["label"] for r in rows if r["do"] == "update"]
        # (on Arch the whole system goes along, so every program's warnings count)
        whole = any(c[:3] == ["sudo", "pacman", "-Syu"] for c in steps)
        warn = [f"{'⛔' if sev == 'block' else '⚠️'} [bold]{escape_markup(t['label'])}:[/bold] {escape_markup(text)}"
                for t in ((rep or {}).get("rows", []) if whole else [r["tool"] for r in rows if r["tool"] and r["do"] == "update"])
                for sev, text in t["notes"] if sev in ("block", "warn")]
        # (without systemd, or on an image-based system, nothing new is installed from here: it said "Install" all the same)
        cant = (platform_issue() or ("", ""))[0] in ("nosystemd", "immutable")
        body = (f"[bold]{'Not possible from here' if cant else 'Install'}:[/bold] " + ", ".join(new) + "\n" if new else "") + ("[bold]Update:[/bold] " + ", ".join(old) + "\n" if old else "")
        body += "\nThese commands run in the terminal, in this order:\n\n[cyan]" + escape_markup(describe_install_plan(steps)) + "[/cyan]"
        if notes:
            body += "\n\n" + "\n".join(f"• {escape_markup(n)}" for n in notes)
        if warn:
            body += "\n\n[bold]Read this first:[/bold]\n" + "\n".join(warn)

        def go() -> None:
            with self.suspend():
                ok = run_admin_steps(steps)
                press_enter()
            have = {d["id"]: d["installed"] for d in scan_dependencies([r["id"] for r in rows])}
            left = [r["label"] for r in rows if not have.get(r["id"])]
            self.prog_ticked -= {r["id"] for r in rows if have.get(r["id"])}
            self.refresh_all()
            self.update_dependency_indicator()
            self.set_status(f"⚠️ Still not installed: {', '.join(left)}" if left else
                            "✅ Done. Looking at the versions again…" if ok else "⚠️ It stopped early: see what it said in the terminal.")
            done = {r["id"] for r in rows if r["do"] == "update"}
            self._start_tool_check(False)
            if ok and done & {"rclone", "fuse"}:
                self._tu_offer_restarts()
            if ok and "zfs" in done:
                self.notify("ZFS was updated: restart the computer, so its two halves match again. Don't run `zpool upgrade` on a pool the "
                            "computer starts from.", title="Programs", severity="warning", timeout=20)

        self._confirm("⬇ Install / update these programs?", body, "Go Ahead", go, variant="warning" if warn else "primary")

    def _handle_syscheck_button(self, bid: str) -> bool:
        if not bid.startswith("btn-prog-"):
            return False
        rows = getattr(self, "prog_rows", [])
        if bid == "btn-prog-go":
            self._prog_go([r for r in rows if r["id"] in self.prog_ticked])
        elif bid == "btn-prog-safe":
            self.prog_ticked |= {r["id"] for r in rows if r["tick"]}
            self.refresh_syscheck_page()
            self.set_status(f"{len(self.prog_ticked)} program(s) ticked. One that says ⚠️ is never ticked for you: press Enter on it first.")
        elif bid == "btn-prog-none":
            self.prog_ticked = set()
            self.refresh_syscheck_page()
        elif bid == "btn-prog-check":
            age = (getattr(self, "tool_report", None) or {}).get("lists_age")
            if age is not None and age > 3 * 86400 and detect_package_manager()[0] in ("apt", "dnf"):
                self._tu_refresh_lists()
            else:
                self._start_tool_check(True)
        return True

