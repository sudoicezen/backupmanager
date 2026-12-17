    # --- LIVE LOG STREAMING ---
    async def _terminate_proc(self, proc: asyncio.subprocess.Process | None) -> None:
        if proc and proc.returncode is None:
            try:
                proc.terminate()
                await asyncio.wait_for(proc.wait(), timeout=2.0)
            except Exception:
                try:
                    proc.kill()
                except Exception:
                    pass

    async def _stop_all_log_procs(self) -> None:
        await asyncio.gather(
            self._terminate_proc(self.journal_proc),
            self._terminate_proc(self.file_proc),
        )
        self.journal_proc = None
        self.file_proc = None

    def _format_log_line(self, source_tag: str, raw_line: str) -> str:
        safe = raw_line.replace("[", "\\[")
        if any(k in raw_line for k in ("ERROR", "Failed", "CRITICAL")):
            return f"{source_tag} [bold red]{safe}[/bold red]"
        if any(k in raw_line for k in ("WARNING", "SKIPPED", "ABORTED")):
            return f"{source_tag} [yellow]{safe}[/yellow]"
        if any(k in raw_line for k in ("Completed", "Started", "Copied", "Moved", "Finished syncing")):
            return f"{source_tag} [green]{safe}[/green]"
        return f"{source_tag} {safe}"

    async def _stream_journal_task(self, unit_filter: str) -> None:
        cmd = ["journalctl", "--user", "-n", "100", "-f", "-o", "short-iso"]
        if unit_filter == "ALL":
            for j in self.state.get("syncs", []):
                if j.get("trigger") == "realtime":
                    cmd.extend(["-u", sync_unit_name(j)])
            for m in self.state["mounts"]:
                if m.get("scope", "user") == "user":
                    svc = m.get("unit_name") or f"rclone-mount-{m['name']}.service"
                    cmd.extend(["-u", svc])
            for rj in self.state.get("restic_jobs", []):
                cmd.extend(["-u", f"restic-backup-{rj['name']}.service"])
            for bj in self.state.get("backup_jobs", []):
                cmd.extend(["-u", f"{backup_unit_base(bj['engine'], bj['name'])}.service"])
        else:
            cmd.extend(["-u", unit_filter])
        if "-u" not in cmd:
            # (nothing of yours runs yet: following the whole journal would fill this page with everything else on
            # the computer — sudo's lines too, with their commands — and keep working in the background for nothing)
            anyjob = any(self.state.get(k) for k in ("syncs", "restic_jobs", "backup_jobs", "backrest_jobs", "mounts"))
            self._append_log_entry("[journald] nothing to follow yet", (
                "[dim]Your jobs here run on a schedule (cron) or as root — their runs are in each job's own log: "
                "Enter on the job › 📜 Last log.[/dim]" if anyjob else
                "[dim]No jobs yet — their logs appear here once you have some (🚀 Set Up a Backup on Home)."
                "[/dim]"))
            return

        header_plain = f"[journald] {' '.join(cmd)}"
        self._append_log_entry(header_plain, f"[bold magenta]▶ Journald:[/bold magenta] {' '.join(cmd)}")
        try:
            self.journal_proc = await asyncio.create_subprocess_exec(
                *cmd,
                stdout=asyncio.subprocess.PIPE,
                stderr=asyncio.subprocess.STDOUT,
            )
            assert self.journal_proc.stdout is not None
            while True:
                line_bytes = await self.journal_proc.stdout.readline()
                if not line_bytes:
                    break
                line = line_bytes.decode("utf-8", errors="replace").rstrip()
                self._append_log_entry(
                    f"[journald] {line}",
                    self._format_log_line("[magenta][journald][/magenta]", line),
                )
        except asyncio.CancelledError:
            await self._terminate_proc(self.journal_proc)
        except FileNotFoundError:
            self._append_log_entry("journalctl command not found.", "[bold red]journalctl command not found.[/bold red]")

    async def _stream_sync_file_task(self) -> None:
        SYNC_LOGS_DIR.mkdir(parents=True, exist_ok=True)
        current_date = ""
        # (asyncio.wait, not wait_for: on Python 3.10 wait_for could swallow the cancel when the app closed — this
        # loop then never ended and a tail kept running; the read is kept across the 5 s waits, never cut mid-line)
        reading: asyncio.Future | None = None

        while self.log_streaming and self.tail_sync_files:
            today_str = datetime.now().strftime("%Y-%m-%d")
            target_file = SYNC_LOGS_DIR / f"sync-{today_str}.log"

            if today_str != current_date:
                if reading is not None:
                    reading.cancel()
                    reading = None
                await self._terminate_proc(self.file_proc)
                current_date = today_str
                self._append_log_entry(
                    f"[sync.log] {target_file}",
                    f"[bold cyan]▶ File Tail:[/bold cyan] {target_file}",
                )

                files = [str(target_file)]
                # root-cron syncs log to a root-owned (readable) folder of their own
                if any(j.get("trigger") == "cron-root" for j in self.state.get("syncs", [])):
                    files.append(str(ROOT_SYNC_LOGS_DIR / str(os.getuid()) / target_file.name))   # (yours only)
                try:
                    self.file_proc = await asyncio.create_subprocess_exec(
                        "tail", "-q", "-n", "100", "-F", *files,
                        stdout=asyncio.subprocess.PIPE,
                        stderr=asyncio.subprocess.DEVNULL,
                    )
                except FileNotFoundError:
                    # An uncaught error in a @work worker exits the whole app.
                    self._append_log_entry(
                        "tail not found (install coreutils).",
                        "[bold red]tail not found (install coreutils) — file log tail disabled.[/bold red]",
                    )
                    return

            assert self.file_proc is not None and self.file_proc.stdout is not None
            try:
                if reading is None:
                    reading = asyncio.ensure_future(self.file_proc.stdout.readline())
                done, _ = await asyncio.wait({reading}, timeout=5.0)
                if not done:
                    continue          # (no new line yet: the date is looked at again)
                reading, fut = None, reading
                try:
                    line_bytes = fut.result()
                except ValueError:     # (one line over 64 KiB — a huge rclone error: skipped, not the app closed)
                    self._append_log_entry("[sync.log] (a very long line was skipped)",
                                           "[dim][sync.log] (a very long line was skipped)[/dim]")
                    continue
                if line_bytes:
                    line = line_bytes.decode("utf-8", errors="replace").rstrip()
                    self._append_log_entry(
                        f"[sync.log] {line}",
                        self._format_log_line("[cyan][sync.log][/cyan]", line),
                    )
                else:
                    # EOF: tail has exited. Reading again returns instantly without yielding, so
                    # without this sleep the loop spun forever and froze the whole UI (and the
                    # exit status could never be collected, so it never broke out).
                    await asyncio.sleep(1.0)
                    current_date = ""
            except asyncio.CancelledError:
                if reading is not None:
                    reading.cancel()
                await self._terminate_proc(self.file_proc)
                break

    def restart_log_stream(self) -> None:
        self.run_log_workers(self.selected_log_unit, self.tail_sync_files)

    @work(exclusive=True)
    async def run_log_workers(self, unit_filter: str, include_file_logs: bool) -> None:
        await self._stop_all_log_procs()
        if not self.log_streaming:
            return

        self.raw_log_buffer.clear()
        self._log_pending.clear()
        try:
            self.query_one("#log-viewer", RichLog).clear()
        except (NoMatches, IndexError):
            pass
        if self.select_mode:
            self.query_one("#log-selectable", TextArea).load_text("")

        tasks = [asyncio.create_task(self._stream_journal_task(unit_filter))]
        if include_file_logs:
            tasks.append(asyncio.create_task(self._stream_sync_file_task()))

        try:
            await asyncio.gather(*tasks)
        except asyncio.CancelledError:
            for t in tasks:
                t.cancel()
            await self._stop_all_log_procs()

    def on_select_changed(self, event: Select.Changed) -> None:
        if sel_empty(event.value):
            return
        if event.select.id == "disc-remote":
            self._on_discovery_source_changed(str(event.value))
        elif event.select.id == "disc-filter":
            with contextlib.suppress(NoMatches):     # (its first value can arrive while the app is closing)
                self._render_discovery_rows()
        elif event.select.id == "cfgbak-source":
            inp = self.query_one("#cfgbak-folder", Input)
            src_ = str(event.value)
            sched_folder = next((d["folder"] for j in self.state.get("cfgbak_jobs", []) for d in j.get("dests", [])
                                 if d["source"] == src_), "")
            inp.value = str(CFGBAK_DEFAULT_DIR) if src_ == LOCAL_SOURCE else (sched_folder or CFGBAK_REMOTE_FOLDER)
            self._cfgbak_list_archives()
        elif event.select.id == "log-unit-select":
            new_val = str(event.value)
            if new_val != self.selected_log_unit:
                self.selected_log_unit = new_val
                if self.log_streaming:
                    self.restart_log_stream()

    def on_checkbox_changed(self, event: Checkbox.Changed) -> None:
        if event.checkbox.id == "sc-only-missing":
            self.refresh_syscheck_page()
            return
        if event.checkbox.id == "tu-auto":
            self.state["tool_update_check"] = bool(event.value)
            save_state(self.state)
            self.set_status("Daily tool version checks " + ("on." if event.value else "off."))
            return
        if event.checkbox.id == "upd-auto":
            self.state["update_check"] = bool(event.value)
            save_state(self.state)
            self.set_status("Automatic update checks " + ("on." if event.value else "off."))
            return
        if event.checkbox.id == "chk-tail-file":
            self.tail_sync_files = event.value
            if self.log_streaming:
                self.restart_log_stream()
        elif event.checkbox.id == "chk-select-mode":
            self.select_mode = event.value
            rich_log = self.query_one("#log-viewer", RichLog)
            sel_area = self.query_one("#log-selectable", TextArea)
            if self.select_mode:
                self._sync_selectable_log_view()
                rich_log.add_class("hidden")
                sel_area.remove_class("hidden")
                sel_area.focus()
                self.set_status("Select & Copy Mode active: click/drag or Shift+Arrows to select, then click 'Copy Selection' or press Ctrl+C.")
            else:
                sel_area.add_class("hidden")
                rich_log.remove_class("hidden")
                self.set_status("Returned to live color log stream.")

    async def action_quit(self) -> None:
        if self.__dict__.get("_key_change") and not self.__dict__.get("_quit_anyway"):
            self._quit_anyway = True
            self.notify("A repository's password is being changed right now. Wait until its window says it's done — or quit again: the change "
                        "is then finished in the background, and the new password is stored.", title="🔑 One moment", severity="warning", timeout=15)
            return
        # Stop a running backup scan first: its rclone child could otherwise keep the process
        # alive after the screen closes.
        if getattr(self, "_disc_cancel", None) is not None:
            self._disc_cancel.set()
        try:
            await asyncio.wait_for(self._stop_all_log_procs(), timeout=3.0)
        except Exception:
            pass
        self.exit()

    def _validate_mount(self, res: dict, editing: dict | None) -> str | None:
        why = ssh_policy_problem([res.get("remote", "")])
        if why:
            return why
        others = [m for m in self.state.get("mounts", []) if m is not editing and m["name"] != (editing or {}).get("name")]
        if not editing and any(m["name"] == res["name"] for m in others):
            return (f"A mount named '{res['name']}' already exists (rclone-mount-{res['name']}.service). "
                    "Each mount needs its own service name — e.g. add the folder: "
                    f"{default_mount_name(res['remote'])}.")
        mp = os.path.normpath(res["mount_point"])
        for m in others:
            omp = os.path.normpath(os.path.expanduser(m.get("mount_point", "")))
            if mp == omp or mp.startswith(omp.rstrip("/") + "/") or omp.startswith(mp.rstrip("/") + "/"):
                return (f"{res['mount_point']} overlaps the mount point of {m.get('unit_name') or m['name']} "
                        f"({m['mount_point']}). Use a separate folder for each mount.")
        mounts_after = others + [res]
        for j in self.state.get("syncs", []):
            problem = sync_loop_problem(j["source"], sync_dests(j), mounts_after)
            if problem:
                return (f"This mount would turn sync job '{j.get('label') or j['id']}' into a loop. {problem}")
        return None

    def _mount_guard(self, kind: str, src: str, path: str, editing: dict | None, proceed) -> None:
        """Never two mounts on one folder; the same thing mounted twice only after 'Mount anyway'."""
        clash, dups = mount_conflicts(self.state, getattr(self, "fstab_entries", None) or
                                      parse_fstab(read_fstab() or ""),
                                      kind, src, path, editing)
        if clash:
            self._result("Mount point already in use", False, clash + "\n\nEach mount needs its own empty folder — "
                                                                    "nothing was changed.")
            return
        if dups:
            self._confirm("⚠️ Already mounted elsewhere",
                          f"[bold]{src}[/bold] is already mounted:\n" + "\n".join(f"• {d}" for d in dups) +
                          f"\n\nMounting it a second time at {path} works, but two mounts of the same place "
                          "double the network traffic and caches, and changes can look out of date in one of "
                          "them. Usually one mount and a link (ln -s) to it is better.",
                          "Mount anyway", proceed, "warning")
            return
        proceed()

    def _save_mount_then_carry(self, old_mount: dict, res: dict) -> None:
        """An rclone mount moved to another folder: offer to move the jobs that use the old folder with it."""
        old, new = (old_mount.get("mount_point") or "").rstrip("/"), (res.get("mount_point") or "").rstrip("/")
        users = [u for u in path_users(self.state, old) if not u.startswith("rclone mount ")] if old and old != new else []
        if not users:
            self._save_mount_entry(res)
            return

        def go(v: dict | None) -> None:
            if v is None:
                return
            self._save_mount_entry(res)
            if v.get("carry"):
                this = [m for m in self.state["mounts"] if m["name"] == res["name"]]
                self.state["mounts"] = [m for m in self.state["mounts"] if m["name"] != res["name"]]
                notes = move_path_everywhere(self.state, old, new, self._prime_sudo())
                self.state["mounts"] = self.state["mounts"] + this    # (it was already saved with its new folder)
                save_state(self.state)
                self.refresh_all()
                self._result(f"Mount moved to {new}", not any(n.startswith("❌") for n in notes), "\n".join(notes))
        self.push_screen(FormModal("📂 Mount point changed", [
            {"kind": "note", "value": f"{res['name']} moves from [bold]{old}[/bold] to [bold]{new}[/bold]. These use "
                                      f"folders in {old}:\n" + "\n".join(f"  • {u}" for u in users[:25])},
            {"kind": "checkbox", "id": "carry", "value": True,
             "label": f"Update them to {new} too (settings and scripts)"}], "Save", "primary"), go)

    @staticmethod
    def _keep_unit_file(f: Path, move: bool = False) -> str:
        """A copy of a unit beside it (an earlier copy is never written over). Returns its name."""
        keep, n = f.with_name(f.name + ".bak-backupmanager"), 2
        while os.path.lexists(keep):
            keep, n = f.with_name(f"{f.name}.bak-backupmanager-{n}"), n + 1
        if move:
            f.rename(keep)
        else:
            shutil.copy2(f, keep)
        return keep.name

    def _save_mount_entry(self, res: dict) -> None:
        old = next((m for m in self.state["mounts"] if m["name"] == res["name"]), None)
        notes: list[str] = []
        was = mount_with_own_flags(old) if old else {}
        res["extra_args"] = list(was.get("extra_args") or [])      # (your own flags stay)
        goes_to = SYSTEMD_USER_DIR / f"rclone-mount-{safe_unit_slug(res['name'])}.service"
        if mount_file_ours(goes_to) is False:      # (a service of that name you made yourself)
            notes.append(f"your own {goes_to.name} is kept as {self._keep_unit_file(goes_to)}")
        unit_path = generate_mount_service(res)     # (it tidies the name: the old entry goes, whatever it was called)
        self.state["mounts"] = [m for m in self.state["mounts"] if m is not old]
        if old and old.get("unit_name") and old["unit_name"] != unit_path.name:
            # The discovered unit had a different filename (or was a system unit). Leaving it
            # running next to the new rclone-mount-*.service stacks two mounts on one path.
            if old.get("scope", "user") == "user":
                run_systemctl_user("disable", "--now", old["unit_name"])
                old_file = Path(old.get("unit_path") or SYSTEMD_USER_DIR / old["unit_name"])
                notes.append(f"replaced {old['unit_name']}" + (f" (kept as {self._keep_unit_file(old_file, move=True)})"
                                                               if old_file.exists() else ""))
            else:
                notes.append(
                    f"system unit {old['unit_name']} still exists — disable it via 'Scan & Fix Stale Mounts'"
                )
        res["unit_name"] = unit_path.name
        res["unit_path"] = str(unit_path)
        self.state["mounts"] = [
            m for m in self.state["mounts"] if m["name"] != res["name"]
        ]
        self.state["mounts"].append(res)
        save_state(self.state)
        run_systemctl_user("daemon-reload")
        if res.get("enable", True):
            run_systemctl_user("reset-failed", unit_path.name)
            run_systemctl_user("enable", "--now", unit_path.name)
            run_systemctl_user("restart", unit_path.name)
            self._verify_unit_started(unit_path.name)
        self.refresh_all()
        if self.selected_log_unit == "ALL" and self.log_streaming:
            self.restart_log_stream()
        extra = f" ({'; '.join(notes)})" if notes else ""
        self.set_status(f"✅ Saved & applied {unit_path.name}{extra}")

    def _prepare_backup_sources(self, sources: list[str], marker: bool) -> None:
        mounts = self.state.get("mounts", [])
        for src in sources:
            if marker:
                ok, err = ensure_sync_marker(src, mounts, create_folder=True)
                if not ok:
                    self.notify(f".sync marker for {src}: {err}", severity="warning", timeout=15)
                continue
            look = path_look(src)
            if look == "dir":
                continue
            if look == "?":
                self.notify(cant_look_text(src) + ": not made.", severity="warning", timeout=15)
                continue
            problem = unmounted_drive_problem(src, mounts)
            if problem:
                self.notify(f"Didn't create {src}: {problem}", severity="warning", timeout=15)
                continue
            try:
                Path(src).mkdir(parents=True, exist_ok=True)
            except OSError as e:
                self.notify(f"Couldn't prepare {src}: {e.strerror or e}", severity="warning")

    def _commit_restic_entry(self, res: dict) -> None:
        if not shutil.which("restic"):
            self.check_utility_dependencies("view-restic", silent_if_ok=False)

        sources = res.get("sources") or [res["source"]]
        sources, res["excludes"], link_notes = resolve_link_sources(sources, res.get("excludes", ""))
        res["sources"], res["source"] = sources, sources[0]
        for n in link_notes:
            self.notify("🔗 " + n, timeout=12)
        self._prepare_backup_sources(sources, res.get("create_marker", True))

        # (the box emptied, nothing typed, the same repository: the job keeps the file it has, also when another job uses it too)
        was = next((j for j in self.state.get("restic_jobs", []) if j["name"] == res["name"]), None)
        keep = was and not res.get("custom_pass_file") and not res.get("raw_pass") and was.get("password_file") and \
            repo_key(was.get("repo", "")) == repo_key(res["repo"])
        pass_path = os.path.expanduser(was["password_file"]) if keep else self._job_password_file(
            "restic", res["name"], res["repo"], free_secret_slug(self.state, res["name"], "restic", res["name"]),
            res.get("custom_pass_file", ""), res.get("raw_pass", ""), not res.get("import_existing"))
        if not pass_path:
            return
        job_entry = {
            "name": res["name"],
            "source": sources[0],
            "sources": sources,
            "repo": res["repo"],
            "schedule": res["schedule"],
            "keep_daily": res["keep_daily"],
            "keep_weekly": res["keep_weekly"],
            "keep_monthly": res["keep_monthly"],
            "keep_yearly": res.get("keep_yearly", 0),
            "excludes": res["excludes"],
            **{k: res[k] for k in ("keep_hourly", "keep_last") if res.get(k)},
            "password_file": str(pass_path),
            "timer_enabled": True,
            "import_existing": bool(res.get("import_existing")),
            **(res.get("adv") or {}),
        }
        previous = next((j for j in self.state.get("restic_jobs", []) if j["name"] == res["name"]), None)
        if previous is None:
            forget_job_notes(RESTIC_LOGS_DIR, res["name"])
        created = previous.get("created") if previous else int(time.time())   # ("just created", not "overdue")
        if created:
            job_entry["created"] = created
        if previous:
            # Editing keeps everything the editor doesn't show (limits & always unlock, alert channel, tag,
            # checks, drills, crumbs, markers…) and the timer as it was; only what the editor shows changes.
            job_entry = {**json.loads(json.dumps(previous)), **job_entry,
                         "timer_enabled": previous.get("timer_enabled", True)}
            for k in ("keep_hourly", "keep_last"):   # (set to 0 in the editor: gone, not kept from before)
                if k in res and not res[k]:
                    job_entry.pop(k, None)
            if repo_key(previous.get("repo", "")) != repo_key(res["repo"]):
                # a new main location: the old one's login file and append-only flag don't belong to it — and when
                # it was one of the job's other destinations, that one's own settings come along
                job_entry.pop("env_file", None)
                job_entry.pop("append_only", None)
                promoted = next((r for r in previous.get("extra_repos") or []
                                 if repo_key(r.get("repo", "")) == repo_key(res["repo"])), None)
                for k in ("env_file", "append_only"):
                    if promoted and promoted.get(k):
                        job_entry[k] = promoted[k]
                for k in ("host", "keep_hourly", "keep_last"):   # (a converted plan's destination: its own)
                    if promoted is not None:
                        if promoted.get(k):
                            job_entry[k] = promoted[k]
                        else:
                            job_entry.pop(k, None)
                if promoted:
                    # its snapshots carry its own tag: keep using (and pruning) that one
                    # (one without a tag of its own got the job's name as its tag, as in split)
                    # (a copy-mode destination holds copies of the main destination's snapshots: their tag)
                    job_entry["tag"] = promoted.get("tag") or (job_tag(previous) if promoted.get("mode") == "copy"
                                                               else res["name"])
                    pt = sorted(set(promoted.get("prune_tags") or []) - {job_entry.get("tag")})
                    if pt:
                        job_entry["prune_tags"] = pt
                    else:
                        job_entry.pop("prune_tags", None)
        if "auto_unlock" in res:
            lim = job_entry.setdefault("limits", {})
            if bool(lim.get("auto_unlock")) != bool(res["auto_unlock"]):
                lim["auto_unlock"] = bool(res["auto_unlock"])
                install_limits("restic", job_entry)
        if previous and previous.get("extra_repos"):
            # Editing the job must keep its extra destinations (managed under 🗂️ Destinations).
            job_entry["extra_repos"] = [r for r in previous["extra_repos"]
                                        if repo_key(r.get("repo", "")) != repo_key(res["repo"])]
        # the editor's on/off switches and timer: applied here, with the rest of the edit (a cancelled edit
        # changes nothing)
        if res.get("dest_on") is not None and previous:
            # the switches belong to the destinations as the editor listed them: matched by address, not by
            # position (the main location may have changed to one of the others)
            flags = {repo_key(r["repo"]): bool(f) for r, f in zip(restic_repos(previous), res["dest_on"])}
            job_entry["disabled"] = not flags.get(repo_key(res["repo"]), True)
            for r in job_entry.get("extra_repos") or []:
                r["disabled"] = not flags.get(repo_key(r["repo"]), not r.get("disabled"))
        if all(r.get("disabled") for r in restic_repos(job_entry)):
            # every destination off (the editor can't show the switches for a single one): keep the main one on
            job_entry["disabled"] = False
            if res.get("dest_on") is not None:
                self.notify("Every destination would have been switched off — the main one stays on. Turn the "
                            "job's timer off instead to pause it.", severity="warning", timeout=10)
        if "timer_enabled" in res:
            job_entry["timer_enabled"] = bool(res["timer_enabled"])
        for loc in res.get("extra_new") or []:   # "Also back up to": more destinations from the start
            if loc in {r["repo"] for r in restic_repos(job_entry)}:
                continue
            known = (res.get("extra_known") or {}).get(loc)   # a repository already in use: its own password
            pw = known or self._job_password_file("restic", "", loc, f"{res['name']}--{slugify(loc, 'dest')}", "", "", True)
            if not pw:
                return
            job_entry.setdefault("extra_repos", []).append({"repo": loc, "password_file": pw,
                                                            "import_existing": bool(known)})
        # (in its place in the list: moved to the end, the cursor stood on another job, and the next key acted on that one)
        put_in_place(self.state.setdefault("restic_jobs", []), job_entry, lambda j: j["name"] == res["name"])
        save_state(self.state)

        ok, msg = generate_restic_backup_files(job_entry, self.state)
        self.refresh_all()
        if self.selected_log_unit == "ALL" and self.log_streaming:
            self.restart_log_stream()
        n_dest = len(restic_repos(job_entry))
        self.set_status((f"✅ {msg} (Keyfile: {pass_path})" + (f" — {n_dest} destinations" if n_dest > 1 else ""))
                        if ok else f"⚠️ {msg}")
        self._job_markers("restic", job_entry, after_save=True)   # a folder without its .sync marker: say so now

    def _skipped_reports_menu(self, key: str | None = None) -> None:
        """📄 What backups didn't back up, and why: the reports their runs wrote (newest first)."""
        live = {f"backrest-{j['name']}" for j in self.state.get("backrest_jobs", [])}
        reps = [f for f in skipped_reports(key) if f.parent == SKIPPED_DIR or
                (_SKIP_NAME_RE.match(f.name) or {"key": ""})["key"] in live]   # (a removed plan's: root's to clean up)
        if not reps:
            self._result("📄 Skipped files", True, "Nothing left out: no backup's latest run skipped a file.\n\n"
                         "When a run can't back something up (a file only root may read, a disk read error…), it "
                         f"writes a report here ({SKIPPED_DIR}), sends it with its ⚠️ alert, and deletes it on its own "
                         "once a run of that job skips nothing again.")
            return

        def show(f: Path):
            def go():
                try:
                    text = f.read_text(encoding="utf-8", errors="replace")
                except OSError as e:
                    text = f"Couldn't read {f}: {e}"
                self._show_text(f"📄 {f.name}", text)
            return go
        items = []
        for f in reps[:40]:
            job, n = skipped_report_info(f)
            when = time.strftime("%Y-%m-%d %H:%M", time.localtime(f.stat().st_mtime))
            items.append((f"{when} · {job[:60]} · {n} item(s)", show(f)))
        self._menu_fns("📄 Skipped files — what backups left out, and why", items)
