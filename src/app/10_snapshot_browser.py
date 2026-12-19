    # ----- snapshot browser (restic) -----
    def _restic_ctx_for_job(self, job: dict, idx: int = 1) -> dict:
        r = restic_repos(job)[idx - 1]
        return {"label": f"{job['name']} → {_no_login(r['repo'])}", "repo": r["repo"], "pass_file": r["password_file"],
                "sudo": False, "env": read_env_file(r.get("env_file", "")), "env_file": r.get("env_file", ""),
                "flags": [], "filter": [], "maps": [],
                "name": job["name"]}

    def _br_pick_dest(self, job: dict, title: str, then) -> None:
        """A merged plan has several repositories: ask which one (snapshots, restore, compare…)."""
        dests = br_dests(job)
        if len(dests) == 1:
            then(self._restic_ctx_for_br(job))
            return
        self._menu_fns(title, [(f"{n}. {d.get('plan_id', '?')} → {_no_login(d['uri'])}   —   {dest_kind_label(d['uri'])[0]}",
                                (lambda d=d: then(self._restic_ctx_for_br({**job, **d, "maps": d.get("maps") or
                                                                            job.get("maps") or []}))))
                               for n, d in enumerate(dests, 1)])

    def _restic_ctx_for_br(self, job: dict) -> dict:
        # runs as root: root's own rclone copy and login file, never a file of yours or a password on its command line
        ctx = _br_drill_ctx(job, job)
        ctx.update(label=f"{job['plan_id']} (from Backrest) → {_no_login(job['uri'])}", sudo=True,
                   maps=job.get("maps", []), name=job["name"])
        return ctx

    def _open_snapshot_browser(self, ctx: dict) -> None:
        if not shutil.which("restic"):
            self.check_utility_dependencies("view-restic", silent_if_ok=False)
            return
        if ctx["sudo"] and not self._prime_sudo():
            return
        if ctx.get("br_job"):
            ok, why = br_ensure_root_files(ctx["br_job"])   # a plan installed by an older version: root's copies first
            if not ok:
                self.notify(why, severity="warning", timeout=15)
        self.push_screen(SnapshotBrowserModal(ctx))

    def _snapshot_restore(self, ctx: dict, snap: dict, path: str | None, is_dir: bool) -> None:
        if ctx.get("kind", "restic") != "restic":
            self._engine_restore(ctx, snap, path, is_dir)
            return
        sid = snap["id"]
        what = f"the whole snapshot {snap.get('short_id', '')}" if path is None else \
            f"{'folder' if is_dir else 'file'} {path}"
        stamp = snap.get("time", "")[:16].replace(":", "").replace("T", "-")
        default_target = str(HOME / f"restore-{ctx['name']}-{stamp}")
        maps = ctx.get("maps") or []
        if maps:
            orig_note = ("Original location = the real folders on this computer that Backrest's paths came from "
                         "(e.g. /sonarr → its folder in your docker config).")
        else:
            orig_note = "Original location = exactly where the files were when they were backed up."
        newer = restic_version() >= (0, 17, 0)
        fields = [
            {"kind": "note", "value": f"Restore [bold]{what}[/bold] from {snap.get('time', '')[:16].replace('T', ' ')}"},
            {"kind": "select", "id": "where", "label": "Restore to:", "value": "folder",
             "options": [("📁 A separate folder (a new one: nothing of yours is touched)", "folder"),
                         ("↩️ The original location (puts the files back in place)", "original")]},
            {"kind": "input", "id": "target", "label": "Folder (for 'a separate folder'):", "value": default_target},
            {"kind": "note", "value": f"[dim]{orig_note} In a separate folder the files keep their full paths, e.g. "
                                      f"<folder>{(path or (snap.get('paths') or ['/'])[0])}.[/dim]"},
        ]
        if newer:
            fields.append({"kind": "select", "id": "overwrite", "label": "Files that already exist:", "value": "if-changed",
                           "options": [("Replace them if they differ (recommended)", "if-changed"),
                                       ("Replace only if the backup copy is newer", "if-newer"),
                                       ("Never replace — only restore missing files", "never"),
                                       ("Always replace", "always")]})
        else:   # (restic before 0.17 has no choice: what's there is replaced — said plainly, not "safe")
            fields.append({"kind": "note", "value": "[yellow]⚠️ This restic (before 0.17) replaces files that already "
                                                    "exist where it restores — there's no 'keep mine' choice. Use a new, "
                                                    "empty folder to be sure nothing is overwritten.[/yellow]"})
        if ctx["sudo"]:
            fields.append({"kind": "checkbox", "id": "mine", "value": True,
                           "label": "Make files restored into a separate folder mine (they're restored as root)"})
        guard_paths = [path] if path else list(snap.get("paths") or [])
        fields += [{"kind": "checkbox", "id": "override", "value": False,
                    "label": "Override protection — I really want to restore over a system or home folder"}]

        def units(p: str) -> list[dict]:
            """What to restore, and to where, to put p back in place (no entry = it has no place on this computer)."""
            if not maps:
                return [{"src": sid, "inc": p, "to": "/", "cut": [], "look": "", "guard": p}]
            out = put_back_units(sid, p, is_dir, maps)
            # a real path (a plan switched to 🔁 real paths: its newer backups hold the folders as they are on this
            # computer): it goes back exactly where it was. Only then — a container path no mapping covers has no
            # place on this computer (it would land in / here)
            if not out and (ctx.get("br_job") or {}).get("real_paths") and p != "/":
                return [{"src": sid, "inc": p, "to": "/", "cut": [], "look": "", "guard": p}]
            return out

        no_place = [p for p in guard_paths if not units(p)]
        if no_place and len(no_place) < len(guard_paths):
            fields.insert(-1, {"kind": "note", "value": "[yellow]⚠️ The original location isn't known for "
                                                        f"{escape_markup(', '.join(no_place))} (not on one of the plan's folder "
                                                        "mappings): left out when you restore to the original location. A "
                                                        "separate folder gets everything.[/yellow]"})

        only_in = {u["look"] for p in guard_paths for x in [units(p)] if x and all(u["look"] for u in x) for u in x}
        if only_in:
            fields.insert(-1, {"kind": "note", "value": "[dim]Back to the original location go the folders mapped from this "
                                                        f"computer: {escape_markup(', '.join(sorted(only_in)))}.[/dim]"})

        def validate(v: dict) -> str | None:
            if v["where"] == "folder":
                t = os.path.expanduser(v["target"].strip())
                if not os.path.isabs(t):
                    return "Use a full path for the folder."
                g = path_guard(t)
                if g and not v.get("override"):
                    return f"Not into {t}: {g}. Pick another folder (or tick Override)."
            else:
                if guard_paths and len(no_place) == len(guard_paths):
                    return "That path isn't on one of the plan's folder mappings, so it has no original location."
                for u in (u for p in guard_paths for u in units(p)):
                    g = path_guard(u["guard"])
                    if g and not v.get("override"):
                        return f"Restoring over {u['guard']}: {g}. Tick Override if you mean it."
            return None

        def commands(v: dict) -> tuple[list[list[str]], list[str]]:
            """(the restic commands, what can't be put back and why). Looks into the backup: never on the screen's thread."""
            # (after a restore that didn't finish, size and date prove nothing: "always" compares what's in the files, and writes what differs)
            how = "always" if v.get("overwrite") == "if-changed" and restore_unfinished(places(v)) else v.get("overwrite")
            ow = ["--overwrite", how] if newer and how else []
            if v["where"] == "folder":
                t = os.path.expanduser(v["target"].strip())
                if ctx["sudo"] and v.get("mine"):
                    # root only READS the backup (restic dump); the files are written by you, as yours — root never
                    # writes into your folder (a link put there mid-restore could aim its writes elsewhere), and
                    # nothing already in the folder changes owner
                    return [mine_restore_cmd(ctx, sid, path, is_dir, t, v.get("overwrite") or "always")], []
                return [restic_ctx_cmd(ctx, "restore", sid, "--target", t,
                                       *(["--include", restic_literal(path)] if path else []), *ow)], []
            todo = [u for p in guard_paths for u in units(p)]
            if path is None and not no_place and all(u["src"] == sid for u in todo):     # (everything, where it was)
                return [restic_ctx_cmd(ctx, "restore", sid, "--target", "/", *ow)] if todo else [], []
            cmds: list[list[str]] = []
            left = [f"{p} — not on one of the plan's folder mappings" for p in no_place]
            for u in todo:
                if u["look"]:      # (a mapping inside what's restored: is it in this backup, and a folder or one file?)
                    typ, why = snap_entry(ctx, snap, u["look"])
                    if typ is None:
                        raise ValueError(f"Couldn't look into the backup for {u['look']}: {why.strip()[-300:]}\n\n"
                                         "Nothing was changed. Try again.")
                    if not typ:
                        left.append(f"{u['look']} — not in this backup")
                        continue
                    if typ != "dir":
                        if os.path.basename(u["look"]) != os.path.basename(u["to"]):
                            left.append(f"{u['look']} — one file, called {u['to']} on this computer: restore it into a "
                                        "separate folder and copy it there")
                            continue
                        u = {**u, "src": f"{sid}:{os.path.dirname(u['look'])}", "to": os.path.dirname(u["to"]),
                             "inc": "/" + os.path.basename(u["look"])}
                cmds.append(restic_ctx_cmd(ctx, "restore", u["src"], "--target", u["to"],
                                           *(["--include", restic_literal(u["inc"])] if u["inc"] else []),
                                           *[a for x in u["cut"] for a in ("--exclude", restic_literal(x))], *ow))
            return [c for i, c in enumerate(cmds) if c not in cmds[:i]], left     # (the same restore once, never twice)

        def places(v: dict) -> list[str]:
            if v["where"] == "folder":
                return restore_places("folder", os.path.expanduser(v["target"].strip()), guard_paths)
            return [os.path.normpath(u["to"] + "/" + u["inc"].lstrip("/")) for p in guard_paths for u in units(p)] or ["/"]

        def go(v: dict | None) -> None:
            if not v or self._restore_cut_off(v, places(v), "always", go):
                return
            # (sudo first: what's read from the backup to build the command needs it too)
            if ctx["sudo"] and not self._prime_sudo():
                return
            dest = "the original location"
            if v["where"] == "folder":
                dest = os.path.expanduser(v["target"].strip())
                if not ctx["sudo"] or v.get("mine"):
                    try:
                        Path(dest).mkdir(parents=True, exist_ok=True)
                    except OSError as e:
                        self._result("♻️ Restore", False, f"The folder {dest} can't be made: {e.strerror or e}. Nothing was "
                                     "restored — pick another folder, or check that its drive is connected and can be written to.")
                        return

            def build() -> None:
                try:
                    cmds, left = commands(v)
                except (OSError, ValueError) as e:
                    self.call_from_thread(self._result, "♻️ Restore", False, str(e))
                    return
                odd = restore_links(ctx, sid, [u for p in guard_paths for u in units(p)], br_recorded_places(next(
                    (j for j in self._br_jobs() if any(d["name"] == ctx["br_job"]["name"] for d in br_dests(j))), ctx["br_job"]))) \
                    if cmds and ctx["sudo"] and ctx.get("br_job") and v["where"] == "original" else []
                if odd:
                    self.call_from_thread(self._confirm, "⚠️ Links are in the way", "Root is going to write the backup's files there, and it "
                                          "can write them THROUGH these links, to where they lead:\n\n  " + "\n  ".join(odd[:15]) +
                                          (f"\n  … and {len(odd) - 15} more" if len(odd) > 15 else "") + "\n\nA folder you moved somewhere "
                                          "else yourself looks like this: then go on. If you don't know these links, something may have put them "
                                          "there: cancel, and restore into a separate folder instead.", "They're right, restore",
                                          lambda: start(cmds, left), "error")
                    return
                self.call_from_thread(start, cmds, left)

            replaces = v.get("overwrite") not in ("never", "if-newer")

            def start(cmds: list[list[str]], left: list[str]) -> None:
                if not cmds:
                    self._result("♻️ Restore", False, "Nothing to restore." + ("\n\n" + "\n".join(left) if left else ""))
                    return
                if len(cmds) == 1:
                    full = cmds[0]
                elif all(c[:2] == ["sudo", "-n"] for c in cmds):   # one root task rather than sudo inside a script
                    full = ["sudo", "-n", "sh", "-c", " && ".join(shlex.join(c[2:]) for c in cmds)]
                else:
                    full = ["sh", "-c", " && ".join(shlex.join(c) for c in cmds)]
                full = restore_on_disk(full, places(v))
                restore_note(full, places(v), replaces)
                self._restored_whole = {**getattr(self, "_restored_whole", {}),
                                        restore_note_id(full): [] if left or v["where"] == "folder" else places(v)}
                self._snapshot_restore_run(f"♻️ Restoring {what} → {dest}", full, left)

            self.set_status("⏳ Getting the restore ready…")
            self.run_worker(build, thread=True, group="snap-restore-prep")

        # (a typed "I agree" only where something of yours can be overwritten — a new, separate folder touches nothing)
        self.push_screen(FormModal("♻️ Restore", fields, "Restore", "warning", validate,
                                   agree=restore_needs_agree), go)

    def _restore_cut_off(self, v: dict, places: list[str], replace: str, go) -> bool:
        """"Never replace" goes by names: a file an earlier restore left half written would stay like that, and it ends
        "done". True: it's asked here what to do, and go() follows."""
        if v.get("overwrite") not in ("never", "if-newer") or v.get("cut_off_asked"):
            return False
        when = restore_unfinished(places)
        if not when:
            return False
        then = {**v, "cut_off_asked": True}
        at = time.strftime("%Y-%m-%d %H:%M", time.localtime(when))
        self._menu_fns(f"⚠️ A restore into this place, started {at}, didn't finish (or it's still running).\n\nFiles it was "
                       "writing may be there only half, and your choice leaves every file that's there as it is.", [
                           ("♻️ Replace the files that differ from the backup (recommended; also ones you changed since)",
                            lambda: go({**then, "overwrite": replace})),
                           ("📄 Leave every file that's there as it is — I looked, none is half",
                            lambda: (restore_looked(places), go(then))),
                           ("✖ Don't restore now", lambda: self.set_status("Nothing was restored."))])
        return True

    @work(group="snap-restore")
    async def _snapshot_restore_run(self, title: str, cmd: list[str], left: list[str] | None = None) -> None:
        rc, out = await self._run_backup_with_progress(title, cmd, dict(os.environ), RESTIC_LOGS_DIR,
                                                       f"{RESTORE_SLUG}-{restore_note_id(cmd)}", True)
        restore_note_done(cmd, rc == 0, out not in ("busy", "refused"))
        if self._left_alone(out, title):
            return
        self.set_status(f"✅ {title} — done." if rc == 0 else f"❌ {title} — failed (exit {rc}).")
        if left:
            self._result("♻️ Restore", rc == 0, ("Done, but for:" if rc == 0 else f"The restore failed (exit {rc}). Also not put "
                         "back:") + "\n\n" + "\n".join(left))
        if rc == 0:
            self._markers_after_restore(getattr(self, "_restored_whole", {}).pop(restore_note_id(cmd), []))

    def _engine_restore(self, ctx: dict, snap: dict, path: str | None, is_dir: bool) -> None:
        kind = ctx["kind"]
        what = f"the whole backup {snap.get('short_id', '')}" if path is None else \
            f"{'folder' if is_dir else 'file'} {path}"
        others = []
        if kind == "kopia" and path is None:
            # (Kopia keeps one snapshot per folder: "the whole backup" was one folder of a job with several — the rest stayed lost)
            mine = (snap.get("paths") or [""])[0]
            what = f"the backup {snap.get('short_id', '')} of {escape_markup(mine)}"
            others = [s for s in ctx.get("sources") or [] if s.rstrip("/") != mine.rstrip("/")]
        stamp = (snap.get("time", "")[:16] or "x").replace(":", "").replace("T", "-")
        fields = [
            {"kind": "note", "value": f"Restore [bold]{what}[/bold] ({kind}, {snap.get('time', '')[:16].replace('T', ' ')})"},
            *([{"kind": "note", "value": "⚠️ Kopia keeps a snapshot per folder: this restores only this one. This job also backs up "
                + ", ".join(escape_markup(o) for o in others) + " — restore each from its own newest snapshot in the list."}] if others else []),
            {"kind": "select", "id": "where", "label": "Restore to:", "value": "folder",
             "options": [("📁 A separate folder (a new one: nothing of yours is touched)", "folder"),
                         ("↩️ The original location (puts the files back in place)", "original")]},
            {"kind": "input", "id": "target", "label": "Folder (for 'a separate folder'):",
             "value": str(HOME / f"restore-{ctx['name']}-{stamp}")},
            {"kind": "note", "value": "[dim]In a separate folder the files keep their full paths inside it.[/dim]"},
        ]
        if kind in ("kopia", "tar"):
            fields.append({"kind": "select", "id": "overwrite", "label": "Files that already exist:", "value": "replace",
                           "options": [("Replace them", "replace"), ("Never replace — only restore missing files", "never")]})
        else:
            fields.append({"kind": "note", "value": "[dim]borg replaces files that already exist.[/dim]"})
        fields.append({"kind": "checkbox", "id": "override", "value": False,
                       "label": "Override protection — I really want to restore over a system or home folder"})
        guard_paths = [path] if path else list(snap.get("paths") or [])

        def validate(v: dict) -> str | None:
            if v["where"] == "folder":
                t = os.path.expanduser(v["target"].strip())
                if not os.path.isabs(t):
                    return "Use a full path for the folder."
                g = path_guard(t)
                if g and not v.get("override"):
                    return f"Not into {t}: {g}. Pick another folder (or tick Override)."
            else:
                for p in guard_paths:
                    g = path_guard(p)
                    if g and not v.get("override"):
                        return f"Restoring over {p}: {g}. Tick Override if you mean it."
            return None

        def go(v: dict | None) -> None:
            if not v:
                return
            t = os.path.expanduser(v["target"].strip())
            places = restore_places(v["where"], t, guard_paths or list(ctx.get("sources") or []))
            if self._restore_cut_off(v, places, "replace", go):
                return
            try:
                cmd, env = snap_restore_cmd(ctx, snap, path, t, v["where"] == "original", v.get("overwrite", ""))
            except Exception as e:
                self.set_status(f"❌ {e}")
                return
            dest = t if v["where"] == "folder" else "the original location"
            cmd = restore_on_disk(cmd, places)
            restore_note(cmd, places, v.get("overwrite") != "never")
            self._restored_whole = {**getattr(self, "_restored_whole", {}), restore_note_id(cmd): places if v["where"] == "original" else []}
            self._engine_restore_run(f"♻️ Restoring {what} → {dest}", cmd, env)

        # (a typed "I agree" only where something of yours can be overwritten — a new, separate folder touches nothing)
        self.push_screen(FormModal("♻️ Restore", fields, "Restore", "warning", validate,
                                   agree=restore_needs_agree), go)

    @work(group="snap-restore")
    async def _engine_restore_run(self, title: str, cmd: list[str], env: dict) -> None:
        rc, out = await self._run_backup_with_progress(title, cmd, env, RESTIC_LOGS_DIR,
                                                       f"{RESTORE_SLUG}-{restore_note_id(cmd)}", False)
        restore_note_done(cmd, rc == 0, out not in ("busy", "refused"))
        if self._left_alone(out, title):
            return
        self.set_status(f"✅ {title} — done." if rc == 0 else f"❌ {title} — failed (exit {rc}).")
        if rc == 0:
            self._markers_after_restore(getattr(self, "_restored_whole", {}).pop(restore_note_id(cmd), []))

    def _markers_after_restore(self, places: list[str]) -> None:
        """Files came back to where they were: the folders that lost their .sync marker get their own one back, or it's asked."""
        if not places or not any(not is_remote_location(x) for x in marker_locations(self.state)):
            return
        self._in_background(lambda: markers_after_restore(self.state, places), self._markers_after_restore_done)

    def _markers_after_restore_done(self, res: dict) -> None:
        def put(locs: list[str]) -> None:
            said = [(p, *marker_put_back(p)) for p in locs]
            bad = [f"{p}: {why}" for p, ok, why in said if not ok]
            good = [p for p, ok, _w in said if ok]
            if good:
                log_activity("Restore", ".sync marker put back: " + ", ".join(good))
                self.set_status("🧷 .sync marker put back in " + ", ".join(good) + ": the jobs on it run again.")
            if bad:
                self._result("🧷 .sync markers", False, "The files are back, but these folders have no .sync marker, and their jobs don't run "
                             "without it (🧷 .sync Markers, Enter on the job, makes it):\n" + "\n".join(bad))
        put(res["put"])
        if res["part"]:
            self._result("🧷 Only part of a folder came back", False, "These folders have no .sync marker, so their jobs don't run. Bring back "
                         "the rest of them first; then 🧷 .sync Markers (Enter on the job) makes the marker:\n  " + "\n  ".join(res["part"]))
        if res["ask"]:
            self._confirm("🧷 Syncs on this folder start again?", "The files are back. A sync that deletes uses:\n  " + "\n  ".join(res["ask"]) +
                          "\n\nIt waits, because the folder lost its .sync marker. With the marker back it runs again, and deletes on the other "
                          "side what isn't here: files newer than this backup, and what the backup leaves out (your excludes). Look first "
                          "whether the other side has files you miss here.", "All is here, put the marker back", lambda: put(res["ask"]),
                          "warning")

    def _engine_ctx(self, engine: str, job: dict, idx: int = 1) -> dict:
        r = restic_repos(job)[idx - 1]
        script = backup_script_path(engine, job["name"])
        if not script.exists():
            generate_engine_backup_files(job, self.state)
        srcs = [x.rstrip("/") for x in job_sources(job)]
        envd: dict[str, str] = {}
        if engine == "borg":
            envd = {"BORG_REPO": r["repo"], "BORG_RSH": "ssh -o BatchMode=yes",
                    "BORG_RELOCATED_REPO_ACCESS_IS_OK": "yes",
                    "BORG_PASSCOMMAND": f"cat {shlex.quote(r['password_file'])}"}
        elif engine == "kopia":
            try:
                pw = Path(r["password_file"]).read_text().strip()
            except OSError:
                pw = ""
            envd = {"KOPIA_CONFIG_PATH": str(kopia_config_path(job, r["repo"])), "KOPIA_PASSWORD": pw,
                    "KOPIA_CHECK_FOR_UPDATES": "false"}
        ctx = {"kind": engine, "label": f"{job['name']} ({engine}) → {_no_login(r['repo'])}", "repo": r["repo"],
               "pass_file": r.get("password_file") or job.get("password_file", ""), "sudo": False, "env": {},
               "envd": envd, "flags": [], "filter": [], "maps": [], "name": job["name"], "script": str(script),
               "repo_index": idx, "sources": srcs, "prefix": r.get("tag") or job["name"],
               "imported": bool(r.get("import_existing")),
               "keep_extra": bool(job.get("keep_extra")),
               "tar_base": os.path.dirname(srcs[0]) if len(srcs) == 1 else "/"}
        return ctx

    # ----- borg / kopia / tar pages: same conveniences as restic -----
    def _engine_pick_jobs_to_run(self, engine: str) -> None:
        jobs = self._engine_jobs(engine)
        if not jobs:
            self.set_status(f"There are no {engine} jobs yet — add one from ≡ Actions.")
            return
        items = [(f"{j['name']}  —  {sources_display(j)} → {_no_login(j['repo'])}"[:110], str(i)) for i, j in enumerate(jobs)]
        pre: set[str] = set()
        try:
            row = self.query_one(f"#{engine}-table", DataTable).cursor_row
            if row is not None and 0 <= row < len(items):
                pre.add(str(row))
        except Exception:
            pass

        def chosen(keys: list[str] | None) -> None:
            if keys:
                self._run_engine_queue(engine, [jobs[int(k)] for k in keys])

        self.push_screen(JobChecklistModal(f"💾 Back up now — which {BACKUP_ENGINES[engine]['label']} jobs?",
                                           items, pre), chosen)

    @work(group="engine-queue")      # (not exclusive, like _run_restic_queue)
    async def _run_engine_queue(self, engine: str, queue: list[dict]) -> None:
        results = []
        for n, job in enumerate(queue, 1):
            script = backup_script_path(engine, job["name"])
            if not script.exists():
                try:
                    generate_engine_backup_files(job, self.state)
                except OSError as e:      # (a full disk: the app ended)
                    self._result("💾 Backup", False, f"'{job['name']}': its script is missing and can't be written: {e.strerror or e}.")
                    continue
            prefix = f"[{n}/{len(queue)}] " if len(queue) > 1 else ""
            title = f"{prefix}💾 {BACKUP_ENGINES[engine]['label']} backup — {job['name']}"
            rc, out = await self._run_backup_with_progress(title, [str(script)], {**os.environ, "REPO_INDEX": "1", "BM_MANUAL": "1"},
                                                          backup_logs_dir(engine), job["name"], restic=False,
                                                          job_key=f"{engine}:{job['name']}")
            if self._left_alone(out, job["name"]):
                results.append(f"⏭ {job['name']} — not started, its repository was in use")
                continue
            run = self._queue_run(title, f"{engine}:{job['name']}")
            cancelled = rc == 130      # (never from the list of runs: an older, cancelled one of the same name may be in it)
            results.append(("⏹ " if cancelled else "✅ " if rc == 0 else "❌ ") + job["name"] +
                           ("" if rc == 0 or cancelled else f" (exit {rc})"))
            if cancelled:
                results += [f"⏭ {j['name']} — skipped" for j in queue[n:]]
                break
            if n < len(queue) and rc == 0:
                self._queue_close(run)
        self.refresh_engine_tables()
        if len(queue) > 1:
            self._show_text("💾 Backup results", "\n".join(results))

    def _engine_status_rows(self, engine: str, units: list[dict] | None = None) -> list[str]:
        live: dict[str, str] = {}
        now = time.time()
        for r in list(getattr(self, "_running_jobs", [])):
            if (r.get("job_key") or "").startswith(engine + ":") and r.get("proc") is not None and \
                    r["proc"].returncode is None:
                live[r["job_key"]] = f"⚡ running · {fmt_duration(int(now - (r.get('start') or now)))}"
        for u in units or []:
            if u["kind"] == engine and f"{engine}:{u['slug']}" not in live:
                live[f"{engine}:{u['slug']}"] = "⚡ running (timer)" + (
                    f" · {fmt_duration(int(now - u['since']))}" if u.get("since") else "")
        out = []
        for j in self._engine_jobs(engine):
            k = f"{engine}:{j['name']}"
            if k in live:
                out.append(live[k])
            else:
                out.append(timer_status_label(get_unit_timer_status(backup_unit_base(engine, j["name"])),
                                              j.get("schedule", "manual")))
        return out

    def _engine_live_tick(self) -> None:
        view = getattr(self, "current_view", "")
        engine = {"view-borg": "borg", "view-kopia": "kopia", "view-tar": "tar"}.get(view)
        if not engine or getattr(self, "_engine_tick_busy", False):
            return
        self._engine_tick_busy = True

        want_health = time.time() - getattr(self, "_engine_health_at", 0.0) > 20

        def work_() -> None:
            try:
                rows = self._engine_status_rows(engine, running_backup_units(self.state))
            except Exception:
                rows = None
            self.call_from_thread(self._engine_live_apply, engine, rows)
            if want_health:
                try:
                    cells = health_cells(self.state, ("borg", "kopia", "tar"))
                except Exception:
                    return
                self.call_from_thread(self._engine_health_apply, cells)

        self.run_worker(work_, thread=True, group="engine-live", exclusive=True)

    def _engine_health_apply(self, cells: dict[str, str]) -> None:
        self._engine_health_cache = cells
        self._engine_health_at = time.time()
        for e in ("borg", "kopia", "tar"):
            self._apply_health_column(f"{e}-table", cells)

    def _engine_live_apply(self, engine: str, rows: list[str] | None) -> None:
        self._engine_tick_busy = False
        if rows is None:
            return
        try:
            t = self.query_one(f"#{engine}-table", DataTable)
        except Exception:
            return
        if t.row_count != len(rows):
            return
        for i, txt in enumerate(rows):
            try:
                t.update_cell_at(Coordinate(i, 5), txt)
            except Exception:
                pass

    def _engine_show_progress(self, engine: str) -> None:
        running: list[tuple[str, dict | None, dict | None]] = []
        for r in getattr(self, "_running_jobs", []):
            if (r.get("job_key") or "").startswith(engine + ":") and r.get("proc") is not None and \
                    r["proc"].returncode is None:
                running.append((r["title"], r, None))
        for u in running_backup_units(self.state):
            if u["kind"] == engine:
                running.append((f"{u['label']} — started by its timer", None, u))
        if not running:
            self.set_status(f"No {engine} backup is running right now.")
            return

        def open_one(i: int) -> None:
            _l, run, unit = running[i]
            if run is not None:
                if not run["modal"].is_attached:
                    self.action_show_progress_for(run)
            else:
                self._watch_unit(unit)

        if len(running) == 1:
            open_one(0)
        else:
            self.push_screen(ActionMenuModal([(lbl, str(i)) for i, (lbl, _r, _u) in enumerate(running)], None,
                                             "📈 Which running backup?"),
                             lambda v: open_one(int(v)) if v is not None else None)

