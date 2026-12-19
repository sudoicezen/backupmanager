    # ----- pre-backup steps (database dumps) -----
    def _job_folders(self, kind: str, job: dict) -> list[str]:
        """Real folders on this computer that the job backs up (where a dump must go to be included)."""
        if kind == "backrest":
            return [m["host"].rstrip("/") for m in job.get("maps", [])] or list(job.get("paths", []))
        return [x.rstrip("/") for x in job_sources(job)]

    def _presteps_field(self, kind: str, draft: dict, job_from_form) -> dict:
        """A form row: '🗄️ Pre-backup Steps / Detect Databases…' button + summary. job_from_form(modal) gives the
        job as the form currently describes it (name, folders); the steps are kept in `draft` until Save."""
        def press(modal) -> None:
            work = {**job_from_form(modal), **draft}

            def changed() -> None:
                draft["pre_steps"], draft["pre_strict"] = work["pre_steps"], bool(work.get("pre_strict"))
                modal.set_status("presteps", presteps_summary(draft["pre_steps"], draft["pre_strict"]))
                with contextlib.suppress(Exception):     # a dump folder added to the job: show it in the form
                    ta = modal.query_one("#f-source", TextArea)
                    if work.get("sources") and parse_source_lines(ta.text) != work["sources"]:
                        ta.text = "\n".join(work["sources"])

            self._presteps_dialog(kind, work, changed)

        return {"kind": "button", "id": "presteps", "label": "🗄️ Pre-backup Steps / Detect Databases…",
                "status": presteps_summary(draft["pre_steps"], draft["pre_strict"]), "on_press": press}

    def _dump_folder_check(self, kind: str, job: dict, folders: list[str], done, retry=None) -> None:
        """Dumps are only in the backup when their folder is. For folders this job doesn't back up: offer to add
        them to its folders (backup jobs), keep them outside, or pick another. done(note) carries on."""
        backed = [os.path.realpath(os.path.expanduser(f)) for f in self._job_folders(kind, job)]
        excl = [os.path.realpath(e) for e in job_excluded_dirs(kind, job)]

        def covered(f: str) -> bool:
            rf = os.path.realpath(os.path.expanduser(f))
            return any(_inside(rf, b) for b in backed) and not any(_inside(rf, e) for e in excl)
        out = list(dict.fromkeys(os.path.expanduser(f).rstrip("/") for f in folders if not covered(f)))
        if not out:
            done("")
            return
        listing = "\n".join(f"  • {f}" for f in out)
        items = []
        if kind in ("restic", "borg", "kopia", "tar"):
            def add() -> None:
                srcs = list(job_sources(job))
                notes = []
                for f in out:
                    with contextlib.suppress(OSError):
                        os.makedirs(f, exist_ok=True)
                    if f not in srcs:
                        srcs.append(f)
                    ok, err = ensure_sync_marker(f, self.state.get("mounts", []), create_folder=True)
                    if not ok:
                        notes.append(f"⚠️ {f}: .sync marker — {err}")
                job["sources"] = srcs
                job["source"] = srcs[0]
                if any(job is j for _k, j in all_jobs(self.state)):       # a saved job: rewrite its script now
                    save_state(self.state)
                    ok, msg = self._regenerate_job(kind, job)
                    if not ok:
                        notes.append(f"⚠️ {msg}")
                done(f"Added to the folders this job backs up: {', '.join(out)}. " + " ".join(notes))
            items.append((f"➕ Add {'it' if len(out) == 1 else 'them'} to the folders this job backs up "
                          "(recommended)", add))
        where = ("Path 1 of this sync" if kind == "sync" else "the plan's folders (✏️ Edit › folder mappings)"
                 if kind == "backrest" else "this job's folders")
        items.append(("Keep it outside — the dumps are made, but this job doesn't back them up",
                      lambda: done("⚠️ The dumps go to a folder this job doesn't back up.")))
        if retry:
            items.append(("📂 Choose another folder…", retry))
        self._menu_fns(f"🗄️ Not in this backup yet:\n{listing}\n\nDumps are only saved by the backup when their "
                       f"folder is part of {where}.", items)

    def _presteps_add_dbmore(self, kind: str, job: dict, saved) -> None:
        cli = container_cli_plain() or "docker"
        rc, out = _run_quiet([cli, "ps", "--format", "{{.Names}}"], timeout=15)
        names = [x for x in out.split() if x] if rc == 0 else []
        srcs = job_sources(job) if kind != "backrest" else []
        fields = [
            {"kind": "select", "id": "type", "label": "Kind:", "value": "sqlite",
             "options": [("SQLite file (e.g. Home Assistant, Vaultwarden, Jellyfin)", "sqlite"),
                         ("MongoDB container (mongodump)", "mongodb"), ("Redis container (its dump.rdb)", "redis")]},
            {"kind": "input", "id": "path", "label": "SQLite: the database file:", "value": ""},
            {"kind": "select", "id": "container", "label": "MongoDB / Redis: container:",
             "value": names[0] if names else "", "options": [(n, n) for n in names] or
             [("(none running)" if rc == 0 else f"({cli} didn't answer — try again)", "")]},
            {"kind": "input", "id": "folder", "browse": "folder",
             "label": "Put the dumps in (any folder — if this job doesn't back it up, you're offered to add it):",
             "value": os.path.join(srcs[0], "db-dumps") if srcs else str(Path.home() / "db-dumps")},
            {"kind": "input", "id": "keep", "label": "Keep the newest:", "value": "3"}]

        def validate(v: dict) -> str | None:
            look = path_look(v["path"].strip()) if v["type"] == "sqlite" else "file"
            if look == "?" and not _root_hook(kind, job):      # (root's job may well read what you can't)
                return cant_look_text(v["path"].strip()) + "."
            if look in ("", "dir"):
                return "That SQLite file doesn't exist."
            if v["type"] == "sqlite" and any(
                    s.get("type") == "sqlite" and os.path.abspath(s.get("path", "")) ==
                    os.path.abspath(os.path.expanduser(v["path"].strip())) for s in job.get("pre_steps") or []):
                return "This job already copies that database before each backup."
            if v["type"] != "sqlite" and not v["container"]:
                return "Pick the container."
            return None if v["keep"].strip().isdecimal() else "Keep: a number."

        def go(v: dict | None) -> None:
            if not v:
                return
            st = {"type": v["type"], "folder": os.path.expanduser(v["folder"].strip()), "keep": int(v["keep"])}
            if v["type"] == "sqlite":
                st["path"] = os.path.expanduser(v["path"].strip())
                st["label"] = f"SQLite copy of {st['path']}"
            else:
                st["container"] = v["container"]
                st["label"] = f"{v['type']} dump of {v['container']}"

            def add(note: str) -> None:
                job.setdefault("pre_steps", []).append(st)
                saved(f"Added: {st['label']}. {note}".strip())
            self._dump_folder_check(kind, job, [st["folder"]], add,
                                    lambda: self._presteps_add_dbmore(kind, job, saved))
        self.push_screen(FormModal("➕ Another kind of database", fields, "Add", "success", validate), go)

    def _presteps_add_vm(self, kind: str, job: dict, saved) -> None:
        if not shutil.which("virsh"):
            self._result("🖥 Virtual machines", False, "virsh (libvirt) isn't installed here.")
            return
        rc, out = _run_quiet(["virsh", "-c", "qemu:///system", "list", "--all", "--name"], timeout=20)
        vms = [x.strip() for x in out.splitlines() if x.strip()] if rc == 0 else []
        if not vms:
            self._result("🖥 Virtual machines", False, "No virtual machines found (qemu:///system) — or you can't ask "
                         "libvirt as yourself (the libvirt group).")
            return
        folders = [os.path.realpath(os.path.expanduser(f)) for f in self._job_folders(kind, job)]
        fields = [
            {"kind": "note", "value": "A running VM's disk changes while it's copied — the copy may not boot. Before "
                                      "the backup this makes it still, and the backup script undoes it when it ends "
                                      "(also after a failure). The VM's definition (XML) is saved too, so it can be "
                                      "re-created with virsh define."},
            {"kind": "select", "id": "vm", "label": "Virtual machine:", "value": vms[0],
             "options": [(x, x) for x in vms]},
            {"kind": "select", "id": "mode", "label": "How:", "value": "snapshot", "options": [
                ("📸 Live snapshot — keeps running; the backup reads the frozen disks (qcow2 / raw files)", "snapshot"),
                ("⏸ Pause it during the backup (seconds to minutes of standstill)", "pause"),
                ("⏹ Shut it down during the backup (the safest copy; it's started again after)", "shutdown")]},
            {"kind": "input", "id": "folder", "label": "Save its definition (XML) in:",
             "value": (folders[0] + "/vm-definitions") if folders else str(HOME / "vm-definitions")},
        ]

        def go(v: dict | None) -> None:
            if not v:
                return
            disks = vm_disks(v["vm"])
            covered = [d for d in disks if any(d == f or d.startswith(f.rstrip("/") + "/") for f in folders)]
            unread = [d for d in disks if not _root_hook(kind, job) and not os.access(d, os.R_OK)]
            st = {"type": "vm", "vm": v["vm"], "mode": v["mode"], "uri": "qemu:///system",
                  "folder": os.path.expanduser(v["folder"].strip()),
                  "label": f"VM {v['vm']}: {dict(snapshot='live snapshot', pause='paused', shutdown='shut down')[v['mode']]}"
                           " during the backup"}
            job.setdefault("pre_steps", []).append(st)
            notes = []
            if disks and len(covered) < len(disks):
                notes.append("⚠️ Not in this job's folders yet — add them, or the disks aren't backed up:\n" +
                             "\n".join("     " + d for d in disks if d not in covered))
            if unread:
                notes.append("⚠️ This job runs as you, and these can only be read by root (libvirt's folder): back "
                             "them up with a job that runs as root, or keep VM disks where you can read them:\n" +
                             "\n".join("     " + d for d in unread))
            if not any(st["folder"] == f or st["folder"].startswith(f.rstrip("/") + "/") for f in folders):
                notes.append(f"⚠️ {st['folder']} (the definition) isn't in this job's folders either.")
            if v["mode"] == "snapshot" and any(d.startswith("/dev/") for d in disks):
                notes.append("⚠️ A disk is a block device (e.g. a zvol): live snapshots need disk files — use ZFS "
                             "snapshots / replication for those, or pause / shut down instead.")
            saved(f"Added: {st['label']}." + ((" " + " ".join(n.splitlines()[0] for n in notes)) if notes else ""),
                  reopen=not notes)
            if notes:
                self._result("🖥 " + st["label"], True, "Added.\n\n" + "\n\n".join(notes))
        self.push_screen(FormModal("🖥 Back up a virtual machine consistently", fields, "Add", "success"), go)

    def _presteps_add_wake(self, kind: str, job: dict, saved) -> None:
        fields = [
            {"kind": "note", "value": "Before the backup: if the machine doesn't answer, send it a Wake-on-LAN packet "
                                      "and wait until it does. (Wake-on-LAN must be on in its BIOS / network settings; "
                                      "it works inside your own network.)"},
            {"kind": "input", "id": "host", "label": "Machine (name or IP):", "value": ""},
            {"kind": "input", "id": "mac", "label": "Its network card's MAC address:", "value": ""},
            {"kind": "input", "id": "port", "label": "Port that answers when it's up:", "value": "22"},
            {"kind": "input", "id": "wait", "label": "Wait up to (seconds):", "value": "180"},
            {"kind": "input", "id": "bcast", "label": "Broadcast address:", "value": "255.255.255.255"},
            {"kind": "input", "id": "after", "label": "Afterwards, if it was asleep, run (empty = leave it on):",
             "value": ""},
            {"kind": "note", "value": "[dim]e.g.  ssh -o BatchMode=yes admin@nas sudo systemctl suspend  — key login, "
                                      "and allow that one command in sudoers there.[/dim]"}]

        def validate(v: dict) -> str | None:
            if not re.match(r"^([0-9A-Fa-f]{2}[:-]){5}[0-9A-Fa-f]{2}$", v["mac"].strip()):
                return "The MAC address looks like aa:bb:cc:dd:ee:ff."
            if not re.match(r"^[A-Za-z0-9_.-]+$", v["host"].strip()):
                return "The machine's name or IP."
            if not (v["port"].strip().isdecimal() and v["wait"].strip().isdecimal()):
                return "Port and wait are numbers."
            return None

        def go(v: dict | None) -> None:
            if not v:
                return
            st = {"type": "wake", "host": v["host"].strip(), "mac": v["mac"].strip(), "port": int(v["port"]),
                  "wait": int(v["wait"]), "broadcast": v["bcast"].strip(), "sleep_after": v["after"].strip(),
                  "label": f"wake {v['host'].strip()} (Wake-on-LAN)"}
            job.setdefault("pre_steps", []).append(st)
            if kind in ("restic", "borg", "kopia", "tar") and job in self._jobs_of(kind):
                self._regenerate_job(kind, job)   # its script runs the 'afterwards' command
            saved(f"Added: {st['label']}.")
        self.push_screen(FormModal("⏰ Wake a machine before the backup", fields, "Add", "success", validate), go)

    def _apply_draft_presteps(self, kind: str, name: str, src: dict) -> None:
        """After Save in the add / edit form: store the steps drafted there and write the job's hook."""
        if "pre_steps" not in src:
            return
        key = "restic_jobs" if kind == "restic" else "backup_jobs"
        job = next((j for j in self.state.get(key, []) if j.get("name") == name and
                    (kind == "restic" or j.get("engine") == kind)), None)
        if not job:
            return
        job["pre_steps"], job["pre_strict"] = list(src["pre_steps"]), bool(src.get("pre_strict"))
        install_pre_hook(kind, job)
        save_state(self.state)

    def _root_commands_ask(self, found: list[tuple[str, dict, list[str]]], go, otherwise=None) -> None:
        """Commands of yours that root would start running: shown as they are, and installed only when you say so."""
        name = lambda j: str(j.get("label") or j.get("plan_id") or j.get("name") or j.get("id"))  # noqa: E731
        text = "\n\n".join(f"{shown_exactly(name(j))}:\n{root_commands_text(cmds, markup=True)}" for _k, j, cmds in found)

        def yes() -> None:
            for k, j, cmds in found:
                ROOT_CMDS_OK.update((job_stem(k, j), c) for c in cmds)
            log_activity("Root", f"Agreed to {sum(len(c) for _k, _j, c in found)} command(s) root runs before a job",
                         ", ".join(name(j) for _k, j, _c in found)[:500])      # (never the commands: one can hold a password)
            go()
        self._confirm("🔐 Root will run this",
                      "This job runs as root, so these commands of its steps can change anything on this computer:\n\n" + text +
                      "\n\nAre they yours, and do you know what they do? If you didn't add them, cancel: something else may have put them "
                      "in your settings.", "Let Root Run It", yes, variant="error", **({"on_cancel": otherwise} if otherwise else {}))

    def _root_rclone_first(self, jobs: list[tuple[str, dict]], go, otherwise=None) -> None:
        """Before root gets a copy of an rclone config for these root jobs (kind, job): settings in it that aren't on the known list are shown exactly
        as they are and allowed one by one value ("Allow this one too"). Nothing new: straight on. Declined: otherwise(), or nothing."""
        found = root_rclone_new(jobs)
        if not found:
            go()
            return
        one = len(found) == 1
        text = "\n\n".join(f"{shown_exactly(where)}:\n    " + shown_exactly(f"[{r}] " if r else "") + shown_exactly(f"{k} = {v}")
                           for where, r, k, v in found)

        def yes() -> None:
            ROOT_RCLONE_OK.update(rclone_setting_id(r, k, v) for _w, r, k, v in found)
            # (never the values: one can be a password)
            log_activity("Root", f"Allowed {len(found)} rclone setting(s) for root", ", ".join(f"[{r}] {k}" if r else k for _w, r, k, _v in found)[:500])
            go()
        self._confirm("🔐 Allow " + ("this rclone setting" if one else "these rclone settings") + " for root too?",
                      "Root uses a copy of your rclone settings, and only with settings known to be safe for it. " +
                      ("This one isn't" if one else "These aren't") + " on that list:\n\n" + text +
                      "\n\nIt may well be fine: an option of a newer rclone, say. Did you put it there, and do you know what it does? If not, "
                      "cancel: something else may have. Your yes is for exactly this value; a changed one is asked about again.",
                      "Allow This One Too" if one else "Allow These Too", yes, variant="error", on_cancel=otherwise,
                      footer="What root runs now goes on as before until you decide. Your own rclone settings aren't changed.")

    def _root_commands_first(self, root_ok: bool, go) -> None:
        """Before every job's files are written again: rclone settings root may not use yet and commands root doesn't run yet (a restored or copied
        setup, a newer rclone) are shown once, all together. Declined: the rest is written, and those jobs or steps are named."""
        def commands() -> None:
            found = root_commands_all_new(self.state) if root_ok else []
            if found:
                self._root_commands_ask(found, go, go)
            else:
                go()
        self._root_rclone_first([("sync", j) for j in self.state.get("syncs") or []] +
                                [("backrest", j) for j in self.state.get("backrest_jobs") or []] if root_ok else [], commands, commands)

    def _presteps_dialog(self, kind: str, job: dict, draft_cb=None) -> None:
        """A small menu: test, detect databases, add / remove steps, what happens when a step fails.
        With draft_cb (opened from an add / edit form) nothing is written until that form is saved."""
        steps = job.setdefault("pre_steps", [])
        opened, strict = [dict(x) for x in steps], job.get("pre_strict")
        name = job.get("plan_id") or job["name"]
        listing = "\n".join(f"  {i}. {st.get('label', st['type'])}" for i, st in enumerate(steps, 1)) or "  (none yet)"
        title = (f"🗄️ Pre-sync Steps — {name}\nRun before every manual or scheduled sync.\n\n"
                 if kind == "sync" else
                 f"🗄️ Pre-backup Steps — {name}\nRun before every backup (scheduled or Backup Now).\n\n") + \
            f"Current steps:\n{listing}"
        items = []
        if steps:
            items.append(("▶ Test the steps now", "test"))
        items += [("🔍 Detect databases in this job's folders", "detect"),
                  ("➕ Add a database dump by hand", "db"),
                  ("➕ Dump SQLite, MongoDB or Redis…", "dbmore"),
                  ("⏰ Wake a sleeping NAS / server first (Wake-on-LAN)…", "wake"),
                  ("⏸ Pause containers while it runs (consistent copy)…", "quiesce"),
                  ("🖥 Back up a virtual machine consistently (pause / shut down / live snapshot)…", "vm"),
                  ("🗄 Restore one of its database dumps…", "dbrestore"),
                  ("➕ Add a command", "cmd")]
        if not draft_cb and _root_hook(kind, job) and root_commands(kind, job):
            items.append(("🔐 What root runs here — check it, and say yes to what's new", "rootcmds"))
        if steps:
            items.append(("🗑 Remove a step", "remove"))
        items.append(("⚙ If a step fails: " + ("skip the backup" if job.get("pre_strict") else "back up anyway, and warn")
                      + "  (change)", "strict"))

        def saved(msg: str = "", reopen: bool = True) -> None:
            if draft_cb:
                draft_cb()
                self.set_status("✅ " + (msg or "Updated.") + " Saved with the job when you press Save.")
            else:
                def without(why: str) -> None:      # (the steps are as they were when this menu opened, like root's file)
                    job["pre_steps"] = steps
                    steps[:] = opened
                    job["pre_strict"] = bool(strict)
                    save_state(self.state)
                    self.set_status(why)
                if _root_hook(kind, job) and not self._prime_sudo():
                    without("❌ Nothing was changed: root runs these steps, so saving them needs your sudo password.")
                    return
                if _root_hook(kind, job):
                    # (a removed step root never ran stays removed, whatever you say to the others: with two of them, neither could go)
                    never = [x for x in opened if x not in job["pre_steps"] and
                             (root_steps_problem([x]) or root_commands_new(kind, {**job, "pre_steps": [x]}))]
                    opened[:] = [x for x in opened if x not in never]
                new = root_commands_new(kind, job)
                if new:
                    self._root_commands_ask([(kind, job, new)], lambda: saved(msg, reopen), lambda: without(
                        "Nothing was changed: root doesn't run " + ("it." if len(new) == 1 else "them.")))
                    return
                ok, out = install_pre_hook(kind, job)
                if not ok and _root_hook(kind, job):      # (listed as a step, and never run)
                    without(f"❌ Nothing was changed: {out}")
                    return
                save_state(self.state)
                if ok and any(st.get("type") == "quiesce" for st in job.get("pre_steps") or []):
                    out2 = self._quiesce_script_update(kind, job)
                    if out2:
                        msg = f"{msg or out} {out2}"
                self.set_status("✅ " + (msg or out) if ok else "❌ " + " — ".join(x for x in (msg, out) if x))
            if reopen:
                self._presteps_dialog(kind, job, draft_cb)

        def go(a: str | None) -> None:
            if a is None:
                return
            if a == "strict":
                job["pre_strict"] = not job.get("pre_strict")
                saved("Saved: " + ("backups are skipped when a step fails." if job["pre_strict"] else
                                   "backups run even if a step fails."))
            elif a == "rootcmds":
                if self._prime_sudo():
                    if root_commands_new(kind, job):
                        saved("Root runs these steps now.")
                    else:
                        self._show_text("🔐 What root runs here", "You agreed to these, and root runs them before each run:\n\n" +
                                        root_commands_text(root_commands(kind, job)))
            elif a == "detect":
                self._presteps_detect(kind, job, saved)
            elif a == "db":
                self._presteps_add_db(kind, job, saved)
            elif a == "cmd":
                self._presteps_add_cmd(kind, job, saved)
            elif a == "quiesce":
                self._presteps_add_quiesce(kind, job, saved)
            elif a == "dbrestore":
                self._db_restore()
            elif a == "dbmore":
                self._presteps_add_dbmore(kind, job, saved)
            elif a == "wake":
                self._presteps_add_wake(kind, job, saved)
            elif a == "vm":
                self._presteps_add_vm(kind, job, saved)
            elif a == "remove":
                self.push_screen(ActionMenuModal([(st.get("label", st["type"]), str(i)) for i, st in enumerate(steps)],
                                                 None, "🗑 Remove which step?"),
                                 lambda x: (steps.pop(int(x)), saved("Removed the step.")) if x is not None
                                 else self._presteps_dialog(kind, job, draft_cb))
            elif a == "test":
                if kind == "backrest" and not self._prime_sudo():
                    return
                if draft_cb and kind == "backrest":      # (root runs them: the same questions as when they're saved)
                    bad = root_steps_problem(steps)
                    if bad:
                        self._result("🗄️ Testing pre-backup steps", False, f"Not tested: {bad}.")
                        return
                    new = root_commands_new(kind, job)
                    if new:
                        self._root_commands_ask([(kind, job, new)], lambda: go("test"),
                                                lambda: self._presteps_dialog(kind, job, draft_cb))
                        return
                if draft_cb:   # not saved yet: test a temporary copy
                    cli = ("docker" if shutil.which("docker") else "podman") if kind == "backrest" else \
                        (container_cli_plain() or "docker")
                    text = pre_hook_script(steps, cli, kind == "backrest")
                    fd, tmp = tempfile.mkstemp(prefix="bm-presteps-", suffix=".sh")
                    with os.fdopen(fd, "w") as fh:
                        fh.write(text)
                    os.chmod(tmp, 0o700)
                    hook = Path(tmp)
                    want = hashlib.sha256(text.encode()).hexdigest()
                else:
                    ok, out = install_pre_hook(kind, job)
                    if not ok:      # (an older file of these steps would be tested)
                        self._result("🗄️ Testing pre-backup steps", False, out)
                        return
                    hook = pre_hook_path(kind, job)
                    want = ""
                if kind == "backrest" and want:
                    # (root never runs a file you could change: root copies it into its own place, checks it's exactly
                    # what the app wrote, and runs that copy)
                    cmd = ["sudo", "-n", "env", "BM_PRESTEP_TEST=1", "sh", "-c",
                           'T=$(mktemp) && trap \'rm -f "$T"\' EXIT && cat -- "$1" > "$T" && '
                           'echo "$2  $T" | sha256sum -c --quiet - && bash "$T"', "sh", str(hook), want]
                elif kind == "backrest":
                    cmd = ["sudo", "-n", "env", "BM_PRESTEP_TEST=1", "bash", str(hook)]
                else:
                    cmd = ["bash", str(hook)]
                self._engine_restore_run("🗄️ Testing pre-backup steps" + (
                    " — as you (the job itself runs them as root)" if kind != "backrest" and _root_hook(kind, job) else ""), cmd, {**os.environ, "BM_PRESTEP_TEST": "1"})

        self.push_screen(ActionMenuModal(items, None, title), go)

    def _presteps_detect(self, kind: str, job: dict, saved) -> None:
        folders = self._job_folders(kind, job)
        self.set_status("🔍 Looking for databases (running containers, compose and .env files)…")

        def work_() -> None:
            try:
                res = detect_databases(folders, job_excluded_dirs(kind, job))
            except Exception as e:  # noqa: BLE001 — show it rather than crash the worker
                res = {"dbs": [], "stopped": [], "notes": [f"Detection failed: {e}"]}
            self.call_from_thread(self._presteps_detected, kind, job, saved, folders, res)

        self.run_worker(work_, thread=True, group="db-detect", exclusive=True)

    def _presteps_detected(self, kind: str, job: dict, saved, folders: list[str], res: dict) -> None:
        have = {st.get("container") for st in job.get("pre_steps", [])}
        dbs = [d for d in res["dbs"] if d["name"] not in have]
        notes = list(res["notes"])
        for d in res["dbs"]:
            for m in d["live_data"]:
                notes.append(f"⚠️ This job backs up {d['name']}'s live database files ({m}). Those copies usually "
                             "can't be restored — keep the dump and consider excluding that folder.")
        for x in res["stopped"]:
            notes.append(f"ℹ️ {x}: a compose file in this backup defines a database that isn't running (only the "
                         "compose file is backed up, not that database's data).")
        if not dbs:
            already = [d["name"] for d in res["dbs"] if d["name"] in have]
            msg = ("No running database containers found." if not res["dbs"] else
                   "Every database found already has a dump step: " + ", ".join(already) + ".")
            self._show_text("🔍 Detect databases", "\n\n".join([msg] + notes))
            return

        def dump_dir(d: dict) -> str:
            cd = d.get("compose_dir") or ""
            if cd and any(_inside(cd, f) for f in folders):
                return cd.rstrip("/") + "/db-dumps"
            return (folders[0] + "/db-dumps") if folders else str(HOME / "db-dumps")

        rows = []
        for d in dbs:
            tag = {"data": "✓", "app": "✓", "config": "–"}.get(d.get("link", ""), "– not linked to this job's folders")
            rows.append((f"{d['name']}  [{d['kind']}, user {d['user']} — {d['user_from']}]\n"
                         f"      {tag} {d['why']} → dumps to {dump_dir(d)}".replace("  ", " "), d["name"]))
        hint = ("Ticked: databases whose data (or whose app's other data) this job backs up — dump them so the backup "
                "can restore them. Not ticked: ones where only the compose / .env files are in this backup; tick one "
                "only if this backup should be able to restore that database too. The user name comes from the "
                "container's own settings or its compose / .env files; dumps keep the newest 3.")
        if notes:
            hint += "\n" + "\n".join(notes)

        def go(chosen: list[str] | None) -> None:
            if not chosen:
                saved("No databases added.")
                return
            picked = [d for d in dbs if d["name"] in chosen]
            fields = [{"kind": "note", "value": "Where should each database's dumps go? Pick any folder (📂 Browse). "
                                                "If this job doesn't back it up yet, you're offered to add it."}]
            for i, d in enumerate(picked):
                fields.append({"kind": "input", "id": f"dir{i}", "browse": "folder", "value": dump_dir(d),
                               "label": f"{d['name']} ({d['kind']}) — dumps go to:"})
            fields.append({"kind": "input", "id": "keep", "label": "Keep the newest N dumps:", "value": "3"})

            def valid(v: dict) -> str | None:
                for i in range(len(picked)):
                    if not os.path.isabs(os.path.expanduser(v[f"dir{i}"].strip() or "x")):
                        return "Use full paths for the dump folders (📂 Browse picks one)."
                return None if v["keep"].strip().isdecimal() and int(v["keep"]) >= 1 else "Keep at least 1 dump."

            def where(v: dict | None) -> None:
                if not v:
                    saved("No databases added.")
                    return
                keep = int(v["keep"])
                dirs = [os.path.expanduser(v[f"dir{i}"].strip()).rstrip("/") for i in range(len(picked))]

                def add(note: str) -> None:
                    for d, folder in zip(picked, dirs):
                        job.setdefault("pre_steps", []).append({
                            "type": d["kind"], "container": d["name"], "user": d["user"], "folder": folder,
                            "keep": keep,
                            "label": f"{'Postgres' if d['kind'] == 'postgres' else 'MySQL/MariaDB'} dump of "
                                     f"'{d['name']}' → {folder} (keep {keep})"})
                    saved(f"Added {len(picked)} database dump(s). {note} Choose ▶ Test the steps now to try "
                          "them.".replace("  ", " "))
                self._dump_folder_check(kind, job, dirs, add, lambda: go(chosen))
            self.push_screen(FormModal("🗄️ Where do the dumps go?", fields, "Next", "success", valid), where)

        self.push_screen(JobChecklistModal("🔍 Databases found", rows, {d["name"] for d in dbs if d["related"]},
                                           hint, "➕ Add Selected", None), go)

    def _presteps_add_db(self, kind: str, job: dict, saved) -> None:
        plain = container_cli_plain()
        cli = _container_cli()
        found = list_db_containers(cli) if cli else []
        silent, found = found is None, found or []
        folders = self._job_folders(kind, job)
        default_folder = (folders[0] + "/db-dumps") if folders else str(HOME / "db-dumps")
        fields: list[dict] = []
        if not cli:
            fields.append({"kind": "note", "value": "[yellow]Docker / Podman isn't available — enter the container "
                                                    "name by hand.[/yellow]"})
        elif silent:
            fields.append({"kind": "note", "value": f"[yellow]{cli[-1]} didn't answer, so the running databases aren't listed — "
                                                    "enter the container name by hand, or try again.[/yellow]"})
        elif not _root_hook(kind, job) and not plain:
            fields.append({"kind": "note", "value": "[yellow]⚠️ Your user can't run docker without sudo, and this job "
                                                    "runs as you, so the dump would fail. Add yourself to the docker "
                                                    "group (sudo usermod -aG docker $USER, then log out and in).[/yellow]"})
        copts = [(f"{c['name']}  ({c['image']})", c["name"]) for c in found] + [("Another container (type it below)", "")]
        fields += [
            {"kind": "select", "id": "container", "label": "Database container:", "options": copts, "value": copts[0][1]},
            {"kind": "input", "id": "other", "label": "…or container name:", "value": ""},
            {"kind": "select", "id": "type", "label": "Database:", "value": found[0]["kind"] if found else "postgres",
             "options": [("PostgreSQL (Immich, Nextcloud, Paperless…) — pg_dumpall", "postgres"),
                         ("MySQL / MariaDB — dump of all databases", "mysql")]},
            {"kind": "input", "id": "user", "label": "Database user (empty = postgres for PostgreSQL, root for MySQL; or the app's user):",
             "value": ""},
            {"kind": "input", "id": "folder", "value": default_folder, "browse": "folder",
             "label": "Save dumps in (any folder — if this job doesn't back it up, you're offered to add it):"},
            {"kind": "input", "id": "keep", "label": "Keep the newest N dumps there:", "value": "3"},
            {"kind": "note", "value": "[dim]Immich: the dump is the supported way to back up its database — keep "
                                      "excluding the live database folder.[/dim]"},
        ]

        def validate(v: dict) -> str | None:
            name = (v["other"].strip() or v["container"]).strip()
            if not name:
                return "Pick or type the container."
            f = os.path.expanduser(v["folder"].strip()).rstrip("/")
            if not os.path.isabs(f):
                return "Use a full path for the dump folder."
            if not v["keep"].strip().isdecimal() or int(v["keep"]) < 1:
                return "Keep at least 1 dump."
            return None

        def go(v: dict | None) -> None:
            if not v:
                return
            name = (v["other"].strip() or v["container"]).strip()
            st = {"type": v["type"], "container": name,
                  "user": v["user"].strip() or ("postgres" if v["type"] == "postgres" else "root"),
                  "folder": os.path.expanduser(v["folder"].strip()).rstrip("/"), "keep": int(v["keep"]),
                  "label": f"{'Postgres' if v['type'] == 'postgres' else 'MySQL/MariaDB'} dump of '{name}' → "
                           f"{os.path.expanduser(v['folder'].strip())} (keep {v['keep']})"}

            def add(note: str) -> None:
                job.setdefault("pre_steps", []).append(st)
                saved(f"Added: {st['label']}. {note} Choose ▶ Test the steps now to try it.".replace("  ", " "))
            self._dump_folder_check(kind, job, [st["folder"]], add, lambda: self._presteps_add_db(kind, job, saved))

        self.push_screen(FormModal("🗄️ Add a database dump", fields, "Add", "success", validate), go)

    def _quiesce_script_update(self, kind: str, job: dict) -> str:
        """Scripts written before 2026.12.04.58 can't start stopped containers again: rewrite this job's."""
        try:
            if kind == "backrest":
                ok, m = install_br_job(job, None)
                save_state(self.state)
            elif kind == "sync":
                ok, m = apply_sync_job(self.state, job)
            elif kind in ("restic", "borg", "kopia", "tar"):
                ok, m = self._regenerate_job(kind, job)
            else:
                return ""
        except Exception as e:  # noqa: BLE001
            ok, m = False, str(e)
        return "" if ok else f"⚠️ The job's script couldn't be updated ({m}) — open the job and Save."

    def _presteps_add_quiesce(self, kind: str, job: dict, saved) -> None:
        """Stop (or pause) containers before the backup and start them again after — files of a stopped app are
        a consistent copy; a running database's files usually are not."""
        cli = _container_cli()
        if not cli:
            self._result("⏸ Pause containers", False, "Docker / Podman isn't available (or needs a password).")
            return
        if not _root_hook(kind, job) and cli[0] == "sudo":
            self._result("⏸ Pause containers", False,
                         "Your user can't run docker without sudo, and this job runs as you — it couldn't stop or "
                         "start them. Add yourself to the docker group (sudo usermod -aG docker $USER, then log out "
                         "and in), or use a root-run job.")
            return
        rc, out = _run_quiet(cli + ["ps", "-a", "--format", "{{.Names}}\t{{.Image}}\t{{.State}}"], timeout=20)
        conts = [l.split("\t") for l in out.splitlines() if l.count("\t") >= 2] if rc == 0 else []
        if not conts:
            self._result("⏸ Pause containers", False, "No containers found." if rc == 0 else
                         f"Couldn't ask which containers there are: {out.strip()[-200:]}")
            return
        folders = [os.path.realpath(os.path.expanduser(f)) for f in self._job_folders(kind, job)]
        rc2, mo = _run_quiet(cli + ["inspect", "-f", "{{.Name}}|{{range .Mounts}}{{.Source}};{{end}}"] +
                             [c[0] for c in conts], timeout=30)
        related = set()
        for line in mo.splitlines() if rc2 == 0 else []:
            name, _, srcs = line.partition("|")
            for src in filter(None, srcs.split(";")):
                if any(_inside(src, f) or _inside(f, src) for f in folders):
                    related.add(name.lstrip("/"))
        have = {c for st in job.get("pre_steps") or [] if st["type"] == "quiesce" for c in st.get("containers") or []}
        rows = [(f"{n}  ({img}, {state})" + ("  ✓ its data is in this job's folders" if n in related else ""), n)
                for n, img, state, *_ in conts if n not in have]
        if not rows:
            self._result("⏸ Pause containers", True, "Every container is already paused or stopped by this job's steps.")
            return
        hint = ("Tick the containers to pause for a consistent copy — they run again when the backup ends, even if it "
                "fails (with 📸 a snapshot backup: right after the snapshot, usually a second or two). Ones not running "
                "then are left alone. ✓ = keeps its data in what this job backs up. Next you pick pause "
                "(recommended) or stop.\nWithout 📸 the pause lasts the whole copy (minutes after the first run) and "
                "gives the state after a power cut, which databases recover from; stop gives a clean shutdown, with "
                "more downtime. For a big database, a dump (🔍 Detect databases) avoids both.")

        def pick(chosen: list[str] | None) -> None:
            if not chosen:
                return

            def mode(m: str | None) -> None:
                if m is None:
                    return
                job.setdefault("pre_steps", []).append({
                    "type": "quiesce", "containers": list(chosen), "mode": m,
                    "label": f"{'Pause' if m == 'pause' else 'Stop'} {', '.join(chosen)} during the backup "
                             "(started again after)"})
                saved(f"Added: {'pause' if m == 'pause' else 'stop'} {', '.join(chosen)} while it runs. "
                      "▶ Test the steps stops and restarts them once.")
            # (pause first — owner, 2026-12-12: "stop" reads as "your apps go down"; pausing freezes them in place)
            self.push_screen(ActionMenuModal([
                ("⏸ Pause them (recommended: frozen in place for the moment it takes, connections kept)", "pause"),
                ("⏹ Stop them instead (only if an app needs it: shut down cleanly, everything written to disk; "
                 "longer downtime)", "stop")], None,
                "⏸ Pause them — or stop them?"), mode)

        self.push_screen(JobChecklistModal("⏸ Pause containers during the backup", rows, related & {r[1] for r in rows},
                                           hint, "➕ Add Selected", None), pick)

    def _presteps_add_cmd(self, kind: str, job: dict, saved) -> None:
        fields = [{"kind": "input", "id": "cmd", "label": "Command (runs with bash; "
                                                         + ("as root" if _root_hook(kind, job) else "as you") + "):",
                   "value": "", "placeholder": "e.g. docker stop paperless"},
                  {"kind": "input", "id": "label", "label": "Short description (optional):", "value": ""}]

        def go(v: dict | None) -> None:
            if v and v["cmd"].strip():
                job.setdefault("pre_steps", []).append({"type": "command", "command": v["cmd"].strip(),
                                                        "label": v["label"].strip() or f"Run: {v['cmd'].strip()[:60]}"})
                saved()

        self.push_screen(FormModal("🗄️ Add a command", fields, "Add", "success"), go)

    # ----- retention preview -----
    def _retention_preview(self, kind: str, job: dict) -> None:
        """What the job's retention ('forget') would remove right now — nothing is deleted."""
        if kind == "backrest":
            if not self._prime_sudo():
                return
            ctx = self._restic_ctx_for_br(job)
            keep = [f"--{k}={v}" for k, v in (job.get("retention") or {}).items()]
            if not keep:
                self._show_text("🗓 Retention", "This plan keeps every snapshot (no retention rules).")
                return
            if any(int(v) for v in (job.get("retention") or {}).values()):
                keep += ["--keep-tag", "bm-held"]      # (as the plan's own clean-up: one set aside stays)
            cmd = restic_ctx_cmd(ctx, "forget", "--dry-run", "--host", job["host"],
                                 *(["--tag", br_forget_tag(job)] if job.get("tags") else []), "--group-by", "", *keep)
        else:
            ctx = self._restic_ctx_for_job(job, 1)

            def _k(v) -> str:     # -1 = keep all: 'unlimited' to restic 0.16+; older: a number no schedule reaches
                n = int(v or 0)
                return ("unlimited" if restic_version() >= (0, 16, 0) else "999999") if n < 0 else str(n)
            # (the same as the job's own forget: held snapshots kept, this computer's (or the plan's) host, and the
            # hourly / last rules a converted plan has — else the preview lists more than the job removes)
            r1 = restic_repos(job)[0]
            extra = [f"--keep-{w}={_k(r1.get(f'keep_{w}'))}" for w in ("hourly", "last") if int(r1.get(f"keep_{w}") or 0)]
            if not any(int(r1.get(f"keep_{w}", job.get(f"keep_{w}", d)) or 0) for w, d in (
                    ("daily", 7), ("weekly", 4), ("monthly", 6), ("yearly", 0), ("hourly", 0), ("last", 0))):
                self._show_text("🗓 Retention", "Every keep number of this job is 0: no rule, so every backup is kept.")
                return
            cmd = restic_ctx_cmd(ctx, "forget", "--dry-run", "--tag", job_tag(job),
                                 "--host", r1.get("host") or socket.gethostname(), "--group-by", "host,tags",
                                 "--keep-tag", "bm-held",
                                 *(f"--keep-{w}={_k(r1.get(f'keep_{w}', job.get(f'keep_{w}', d)))}"
                                   for w, d in (("daily", 7), ("weekly", 4), ("monthly", 6), ("yearly", 0))), *extra)
        self.set_status("🗓 Working out what retention would remove…")

        def work_() -> None:
            rc, out = _run_quiet(cmd, timeout=1800)
            total = sum(int(x) for x in re.findall(r"remove (\d+) snapshots?", out))
            head = (f"Retention would remove {total} snapshot(s) now (dry run — nothing was deleted).\n\n" if rc == 0
                    else "restic reported a problem:\n\n")
            self.call_from_thread(self._show_text, f"🗓 Retention preview — {job.get('plan_id') or job['name']}",
                                  head + out.strip())
            self.call_from_thread(self.set_status, "")

        self.run_worker(work_, thread=True, group="retprev")

    # ----- speed limits & run conditions -----
    def _limits_dialog(self, kind: str, job: dict) -> None:
        lim = job.setdefault("limits", {})
        fields = [
            {"kind": "note", "value": f"[bold]{job.get('plan_id') or job['name']}[/bold] — apply to scheduled runs; "
                                      "Backup Now in the app ignores the hours / battery / metered rules (limits and "
                                      "low priority still apply)."},
            {"kind": "input", "id": "up", "label": "Upload limit in MB/s (0 = no limit):",
             "value": f"{(lim.get('up_kib') or 0) / 1024:g}"},
            {"kind": "input", "id": "down", "label": "Download limit in MB/s (0 = no limit — affects restores and checks):",
             "value": f"{(lim.get('down_kib') or 0) / 1024:g}"},
            {"kind": "checkbox", "id": "low", "value": lim.get("low_priority", True),
             "label": "Low CPU and disk priority, so the computer stays responsive"},
            {"kind": "input", "id": "window", "label": "Only run between these hours, e.g. 22-6 (blank = any time):",
             "value": lim.get("window", "")},
            {"kind": "checkbox", "id": "battery", "value": bool(lim.get("battery")),
             "label": "Skip when running on battery (laptops)"},
            {"kind": "checkbox", "id": "metered", "value": bool(lim.get("metered")),
             "label": "Skip on a metered connection (phone hotspot…) — needs NetworkManager"},
            {"kind": "note", "value": "[dim]Skipped runs show up as overdue on the home page if they keep being "
                                      "skipped.[/dim]"},
        ]

        def validate(v: dict) -> str | None:
            for k in ("up", "down"):
                try:
                    if not 0 <= float(v[k] or 0) < 1e6:      # ("inf" and "nan" are numbers too)
                        raise ValueError
                except ValueError:
                    return "Limits must be numbers (MB/s)."
            w = v["window"].strip()
            if w and not re.fullmatch(r"([01]?\d|2[0-3])-([01]?\d|2[0-4])", w):
                return "Hours look like 22-6 or 1-5 (start-end, 24-hour clock)."
            if w and int(w.split("-")[0]) == int(w.split("-")[1]):   # (9-9 skipped every scheduled run; 0-24 is any time)
                return "Start and end are the same hour — leave it empty to run at any time."
            return None

        def go(v: dict | None) -> None:
            if not v:
                return
            if kind == "backrest" and not self._prime_sudo():
                return
            job["limits"] = {"up_kib": int(float(v["up"] or 0) * 1024), "down_kib": int(float(v["down"] or 0) * 1024),
                             "low_priority": bool(v["low"]), "window": v["window"].strip(),
                             "battery": bool(v["battery"]), "metered": bool(v["metered"]),
                             "auto_unlock": bool(lim.get("auto_unlock"))}
            ok, msg = install_limits(kind, job)
            # make sure the job's script loads them (regenerate it)
            ok2, msg2 = self._regenerate_job(kind, job)
            save_state(self.state)
            self.set_status(("✅ " if ok and ok2 else "❌ ") + f"Limits & conditions: {msg}" +
                            ("" if ok2 else f" But writing the job's files again didn't end well, so it may not use them yet: {msg2}"))

        self.push_screen(FormModal("🚦 Limits & Conditions", fields, "Save", "success", validate), go)

    # ----- Backrest plan → this computer's rclone config -----
    def _br_use_user_conf(self, job: dict) -> None:
        if _uses_own_rclone_conf(job):
            self._result("Already using your rclone config", True,
                         f"{job['name']} already uses this computer's rclone config ({job.get('rclone_conf') or rclone_config_path()})"
                         " — nothing to switch. Remote Setup's edit, test, reconnect and rename cover it.")
            return
        if not self._prime_sudo():
            self._result("rclone config", False, "Switching needs your sudo password (the plan runs as root).")
            return
        self._confirm("🔗 Use this computer's rclone config",
                      f"[bold]{job['name']}[/bold] uses a remote from Backrest's rclone config ({job['rclone_conf']}). "
                      f"Switching copies it into your rclone config ({rclone_config_path()}) — under a new name only "
                      "if yours already has a different remote with that name — so Remote Setup's edit, test, "
                      "reconnect and rename cover this plan.\n\n"
                      "  [green]+[/green] one place for all your remotes\n"
                      "  [green]+[/green] login refreshes (OAuth tokens) are saved in your config\n"
                      "  [red]−[/red] Backrest's own file is no longer used by this plan (it isn't changed)\n\n"
                      "Afterwards it tests the plan with your config — the remote is reachable, the restic repository "
                      "is there and opens — and switches back automatically if the test fails.",
                      "Switch & test", lambda: self._br_switch_confs([job]), "primary")

    def _br_switch_confs(self, jobs: list[dict]) -> None:
        # (root reads your config from then on: a setting in it root may not use yet is asked about now — in both, the remote is copied over)
        mine = str(rclone_config_path())
        self._root_rclone_first([("backrest", {**j, "rclone_conf": rc}) for j in jobs for rc in (j.get("rclone_conf", ""), mine)],
                                lambda: self._br_switch_confs_start(jobs))

    def _br_switch_confs_start(self, jobs: list[dict]) -> None:
        self.set_status(f"🔗 Switching {len(jobs)} plan(s) to this computer's rclone config…")
        self.notify("Switching… this takes a few seconds.", title="🔗 rclone config", timeout=4)
        self.run_worker(lambda: self._br_switch_confs_work(jobs), thread=True, group="br-conf", exclusive=True)

    def _br_switch_confs_work(self, jobs: list[dict]) -> None:
        notes = []
        for n, job in enumerate(jobs, 1):
            self.call_from_thread(self.set_status, f"🔗 [{n}/{len(jobs)}] {job['name']}: switching and testing…")
            prev = json.loads(json.dumps(job))
            ok, msg = br_adopt_user_conf(job)
            if ok and not _uses_own_rclone_conf(job):
                ok = False
            if ok:
                iok, imsg = install_br_job(job, None)
                ok, msg = (ok and iok), (msg if iok else imsg)
                if not iok:      # (its settings named your config, while root went on with the other)
                    msg = f"{imsg}. {br_put_back(job, prev) or 'It still uses the config it had.'}"
            if ok:   # prove it works before keeping it
                tok, tmsg = br_test_repo(job)
                if tok:
                    msg += f"\n    🧪 test: {tmsg}"
                else:
                    left = br_put_back(job, prev)
                    ok, msg = False, ((f"the test failed. {left}" if left else
                                       "the test failed, so it was switched back to Backrest's rclone config "
                                       "(backups keep working as before).") + f"\n    🧪 {tmsg}")
            if (job.get("check") or {}).get("enabled"):
                install_check("backrest", job, self.state)
            notes.append(("✅ " if ok else "❌ ") + f"{job['name']}: {msg}")
        bad = any(n.startswith("❌") for n in notes)
        self.call_from_thread(save_state, self.state)
        self.call_from_thread(self.refresh_all)
        self.call_from_thread(self._result, "Backrest plans → this computer's rclone config", not bad,
                              ("Done — tested and working with your rclone config." if not bad else
                               "Some plans couldn't be switched — details below.") + "\n\n" + "\n".join(notes))

    def _br_conf_startup_check(self) -> None:
        """Plans imported by an older version still use Backrest's rclone.conf: offer the switch once."""
        old = [j for j in self.state.get("backrest_jobs", [])
               if j.get("uri", "").startswith("rclone:") and not _uses_own_rclone_conf(j)]
        if not old or self.state.get("br_conf_switch_asked"):
            return
        self.state["br_conf_switch_asked"] = True
        save_state(self.state)

        def yes() -> None:
            if self._prime_sudo():
                self._br_switch_confs(old)

        self._confirm("🔗 Your Backrest plans still use Backrest's rclone config",
                      f"{len(old)} plan(s) imported from Backrest ({', '.join(j['name'] for j in old)}) read their "
                      "remotes from Backrest's own rclone.conf, so the Remotes page (edit, test, reconnect, rename) "
                      "doesn't cover them. Switch them to this computer's rclone config now? Each remote is copied "
                      "into yours (under a new name only if yours has a different remote with that name); "
                      "Backrest's file isn't changed.\n\n[dim]You can also do it later per plan: ≡ Actions → "
                      "🔗 Use This Computer's rclone Config.[/dim]\n\nEach plan is tested right after the switch "
                      "(remote reachable, repository found and opened); a plan that fails the test is switched back.",
                      "Switch & test", yes, "primary")

    # ----- removing an rclone mount (user units made here, or system units found on the computer) -----
    def _sudo_systemctl(self, *args: str) -> tuple[bool, str]:
        r = subprocess.run(["sudo", "-n", "systemctl", *args], capture_output=True, text=True)
        return r.returncode == 0, (r.stderr or r.stdout).strip()

    def _remove_mount(self, mount: dict) -> None:
        svc = mount.get("unit_name") or f"rclone-mount-{mount['name']}.service"
        system = mount.get("scope") == "system"
        path = system_mount_unit(mount) if system else mount.get("unit_path") or str(SYSTEMD_USER_DIR / svc)
        if system and not path:
            self.state["mounts"] = [m for m in self.state["mounts"] if m is not mount]
            save_state(self.state)
            self.refresh_all()
            self._result(f"Mount {mount['name']}", True, f"Taken off the list. Its entry names {mount.get('unit_path') or svc} as its system "
                         f"service, which isn't a service file in {SYSTEMD_SYSTEM_DIR}, so no file was touched.")
            return
        svc = os.path.basename(path) if system else svc
        where = (f"a system service ({path}) — not one this tool made; removing it needs sudo" if system
                 else f"a user service ({path})")

        def drop_from_list() -> None:
            self.state["mounts"] = [m for m in self.state["mounts"] if m is not mount]

        def remove(v: dict | None) -> None:
            if v is None:
                return
            if v.get("how") == "forget":
                drop_from_list()
                ign = self.state.setdefault("ignored_mount_units", [])
                if path not in ign:
                    ign.append(path)
                save_state(self.state)
                self.refresh_all()
                self._result(f"Mount {mount['name']}", True, f"Removed from the list — {svc} itself is untouched and "
                             "keeps running, and it won't be added back when the tool starts.")
                return
            notes = []
            if system and not self._prime_sudo():
                self._result(f"Mount {mount['name']}", False, "Removing a system service needs sudo — nothing "
                             "was changed.")
                return
            kept = trash_save("mount", mount, [path], [(svc, "system" if system else "user")])
            if kept:
                notes.append(kept)
            if system:
                ok, out = self._sudo_systemctl("disable", "--now", svc)
                notes.append("⏹ stopped and disabled" if ok else f"⚠️ disable: {out}")
                unmount_path_lazy(mount["mount_point"])
                r = subprocess.run(["sudo", "-n", "rm", "-f", "--", path], capture_output=True, text=True)
                gone = r.returncode == 0 and not Path(path).exists()
                notes.append(f"🗑 deleted {path}" if gone else f"❌ couldn't delete {path}: {(r.stderr or '').strip()}")
                self._sudo_systemctl("daemon-reload")
                self._sudo_systemctl("reset-failed", svc)
            else:
                ok, out = run_systemctl_user("disable", "--now", svc)
                notes.append("⏹ stopped and disabled" if ok else f"⚠️ disable: {out}")
                unmount_path_lazy(mount["mount_point"])
                gone = True
                for f in {Path(path), SYSTEMD_USER_DIR / svc}:
                    try:
                        if f.exists():
                            f.unlink()
                            notes.append(f"🗑 deleted {f}")
                    except OSError as e:
                        gone = False
                        notes.append(f"❌ couldn't delete {f}: {e.strerror}")
                run_systemctl_user("daemon-reload")
                run_systemctl_user("reset-failed", svc)
            if gone:
                drop_from_list()
                ign = self.state.get("ignored_mount_units", [])
                if path in ign:
                    ign.remove(path)
            save_state(self.state)
            self.refresh_all()
            if self.log_streaming:
                self.restart_log_stream()
            self._result(f"Mount {mount['name']}", gone, "\n".join(notes) + (
                "" if gone else "\n\nThe service file is still there, so it would come back the next time the tool "
                                "starts — it stays in the list until it can be deleted (or choose 'only remove it "
                                "from this list')."))

        self.push_screen(FormModal(f"Remove the mount {mount['name']}?", [
            {"kind": "note", "value": f"{mount.get('remote', '')} → {mount['mount_point']}\nIt's {where}."},
            {"kind": "select", "id": "how", "label": "What should happen?", "value": "delete", "options": [
                ("Stop it, unmount it and delete the service (it won't come back)", "delete"),
                ("Only remove it from this list — leave the service running", "forget")]},
            {"kind": "note", "value": "[dim]Files on the remote aren't touched either way.[/dim]"}],
            "Remove", "error", agree=lambda v: v.get("how") == "delete", agree_footer=AGREE_RESTORABLE), remove)

