    # ----- 🗄 restore a database dump -----
    def _db_restore(self, container: str | None = None, cli: list[str] | None = None) -> None:
        cli = cli or _container_cli()
        if not cli:
            self._result("🗄 Restore a database", False, "Docker / Podman isn't available (or needs a password).")
            return
        steps = [x for x in db_dump_steps(self.state) if not container or x[2]["container"] == container]
        if not steps:
            if not container:
                self._result("🗄 Restore a database", False,
                             "None of your jobs dumps a database yet. Add one: Enter on a backup job › Pre-backup "
                             "steps › 🔍 Detect databases. Then its dumps are in every backup, ready to put back.")
                return

            def typed(v: dict | None) -> None:
                if v:
                    st = {"type": v["type"], "container": container, "user": v["user"].strip(), "folder": ""}
                    self._db_restore_file(st, cli)
            self.push_screen(FormModal(f"🗄 Restore a dump into {container}", [
                {"kind": "select", "id": "type", "label": "Database:", "value": "postgres",
                 "fill": {"postgres": {"user": "postgres"}, "mysql": {"user": "root"}},
                 "options": [("PostgreSQL", "postgres"), ("MySQL / MariaDB", "mysql")]},
                {"kind": "input", "id": "user", "label": "Database user:", "value": "postgres"}],
                "Next ›", "primary"), typed)
            return
        if len(steps) == 1:
            self._db_restore_source(*steps[0], cli)
            return
        self._menu_fns("🗄 Which database?", [
            (f"{st['container']} ({st['type']}) — dumped by {job_title(k, j)}", (lambda k=k, j=j, st=st:
                                                                                self._db_restore_source(k, j, st, cli)))
            for k, j, st in steps])

    def _db_restore_source(self, kind: str, job: dict, st: dict, cli: list[str]) -> None:
        items = []
        for p in dumps_on_disk(st)[:8]:
            try:
                info = f"{human_size(p.stat().st_size)}, {time.strftime('%Y-%m-%d %H:%M', time.localtime(p.stat().st_mtime))}"
            except OSError:
                info = ""
            items.append((f"💾 {p.name}  ({info} — still on this computer)",
                          (lambda p=p: self._db_restore_confirm(st, cli, str(p), [], p.name))))
        if kind in ("restic", "borg"):
            items.append(("🕘 An older one, from a backup (pick the date)…",
                          lambda: self._pick_restic_repo(job, "Take it from which backup destination?",
                                                         lambda idx: self._db_restore_snaps(kind, job, st, cli, idx))))
        items.append(("📄 A .sql.gz file I'll point to…", lambda: self._db_restore_file(st, cli)))
        self._menu_fns(f"🗄 Restore {st['container']} ({st['type']}) — from which dump?", items)

    def _db_restore_file(self, st: dict, cli: list[str]) -> None:
        def go(v: dict | None) -> None:
            if not v:
                return
            p = os.path.expanduser(v["path"].strip())
            if not os.path.isfile(p):
                self._result("🗄 Restore a database", False, f"{p} isn't a file.")
                return
            self._db_restore_confirm(st, cli, p, [], os.path.basename(p))
        self.push_screen(FormModal("📄 Which dump file?", [
            {"kind": "input", "id": "path", "label": "Path to the .sql.gz dump:",
             "value": str(Path(os.path.expanduser(st.get("folder") or "~")))}], "Next ›", "primary"), go)

    @work(thread=True, exclusive=True, group="db-restore")
    def _db_restore_snaps(self, kind: str, job: dict, st: dict, cli: list[str], idx: int) -> None:
        ctx = self._restic_ctx_for_job(job, idx) if kind == "restic" else self._engine_ctx(kind, job, idx)
        snaps, err = snap_list(ctx)
        if snaps is None:
            self.call_from_thread(self._result, "🗄 Restore a database", False, f"Couldn't list the backups: {err}")
            return
        snaps = sorted(snaps, key=lambda x: x.get("time", ""), reverse=True)[:40]
        self.call_from_thread(self._menu_fns, "🕘 From the backup made on…", [
            (f"{s.get('time', '')[:16].replace('T', ' ')}   ({s.get('short_id') or s['id'][:12]})",
             (lambda s=s: self._db_restore_in_snap(kind, ctx, st, cli, s))) for s in snaps])

    @work(thread=True, exclusive=True, group="db-restore")
    def _db_restore_in_snap(self, kind: str, ctx: dict, st: dict, cli: list[str], snap: dict) -> None:
        folder = os.path.expanduser(st["folder"]).rstrip("/")
        nodes, err = snap_ls(ctx, snap, folder)
        files = sorted([n for n in nodes or [] if n["type"] == "file" and is_dump_of(n["path"], st["container"])],
                       key=lambda n: n["path"], reverse=True)
        if not files:
            self.call_from_thread(self._result, "🗄 Restore a database", False,
                                  f"That backup has no dump of {st['container']} in {folder}." + (f"\n{err}" if err else ""))
            return
        # a private folder (only you can read it): a database dump is all of that database's data
        tmp = os.path.join(tempfile.mkdtemp(prefix="bm-dbrestore-"), "dump.sql.gz")

        def extract(n: dict) -> list[str]:
            if kind == "restic":
                return ["bash", "-c", shlex.join(restic_ctx_cmd(ctx, "dump", snap["id"], n["path"])) +
                        f" > {shlex.quote(tmp)}"]
            env = ["env"] + [f"{k}={v}" for k, v in ctx.get("envd", {}).items()]
            return ["bash", "-c", shlex.join(env + ["borg", "extract", "--stdout", f"{ctx['repo']}::{snap['id']}",
                                                    n["path"].lstrip("/")]) + f" > {shlex.quote(tmp)}"]
        self.call_from_thread(self._menu_fns, f"🗄 Dumps of {st['container']} in that backup", [
            (f"{os.path.basename(n['path'])}  ({human_size(n.get('size') or 0)})",
             (lambda n=n: self._db_restore_confirm(st, cli, tmp, extract(n),
                                                   f"{os.path.basename(n['path'])} from the backup of "
                                                   f"{snap.get('time', '')[:16].replace('T', ' ')}")))
            for n in files])

    def _db_restore_confirm(self, st: dict, cli: list[str], dump: str, fetch: list[str], label: str) -> None:
        c = st["container"]
        sib = compose_siblings(cli, c)
        fields = [
            {"kind": "note", "value": f"Load [bold]{label}[/bold] into [bold]{c}[/bold] ({st['type']})."},
            {"kind": "checkbox", "id": "safety", "value": True,
             "label": "First save the database as it is now (a safety dump next to the others)"},
        ]
        if sib:
            fields.append({"kind": "checkbox", "id": "stop", "value": True,
                           "label": f"Stop the app while loading ({', '.join(sib)}) and start it again after"})

        def go(v: dict | None) -> None:
            if not v:
                return
            folder = os.path.expanduser(st.get("folder") or "~")
            script = db_restore_script(st, cli, dump, bool(v.get("safety")), sib if v.get("stop") else [], bool(fetch))
            cmds = ([fetch] if fetch else []) + [["bash", "-c", script]]

            def run() -> None:
                ok = self._run_terminal_steps(cmds, f"🗄 Restoring {c} from {label}")
                log_activity("Restore", f"Database {c} restored from {label}" + ("" if ok else " (problems)"))
                self._result("🗄 Database restore", ok, f"{c} now holds the data from {label}." if ok else
                             "Something went wrong — the output is in the terminal above. The safety dump (if you "
                             "made one) is in " + folder + ".")
            self._confirm(f"Replace the database in {c}?",
                          f"Everything currently in {c}'s databases is replaced by {label}. Changes since that dump "
                          "are lost — unless you keep the safety dump ticked.", "🗄 Restore it", run)
        self.push_screen(FormModal(f"🗄 Restore {c}", fields, "Next ›", "primary"), go)

    # ----- ♻ restore a whole compose stack -----
    def _stack_restore(self, s: dict, cli: list[str], compose: list[str]) -> None:
        # (checked BEFORE realpath: realpath("") is the folder the app runs in — usually your whole home)
        raw = os.path.expanduser(str(s.get("dir") or "").strip())
        sdir = os.path.realpath(raw) if raw.startswith("/") else ""
        if not sdir or sdir == "/" or not compose:
            self._result("♻ Restore the stack", False, "This stack's folder isn't known, so it can't be restored here.")
            return
        # (a stack that's down or was removed has no containers to look at: its compose files still say which
        # containers it has and which folders they use — without that, its database dump wasn't loaded (it started
        # empty) and folders outside the stack's own weren't restored)
        cnames, cbinds = compose_layout(compose)
        have = {c["name"] for c in s.get("containers") or []}
        s = {**s, "containers": list(s.get("containers") or []) + [
            {"name": n, "labels": {"com.docker.compose.service": svc}} for n, svc in cnames.items() if n not in have]}
        names = [c["name"] for c in s.get("containers") or [] if c["name"] in have]
        # (folders it mounts that don't exist (yet) are kept: on a rebuilt computer they're exactly what's missing)
        binds: list[str] = [os.path.realpath(b) for b in cbinds if stack_restore_folder_ok(b, sdir)]
        if not cnames:
            s["layout_unread"] = True
        if names:
            rc, out = _run_quiet(cli + ["inspect"] + names, timeout=30)
            try:
                for info in json.loads(out) if rc == 0 else []:
                    for m in info.get("Mounts") or []:
                        src = m.get("Source") or ""
                        if m.get("Type") == "bind" and m.get("RW", True) and os.path.isdir(src) and \
                                stack_restore_folder_ok(src, sdir):
                            binds.append(os.path.realpath(src))
            except ValueError:
                pass
        folders = [sdir] + sorted({b for b in binds if not (b == sdir or b.startswith(sdir + "/"))})
        jobs = []
        for kind, j in all_jobs(self.state):
            if kind in ("restic", "borg"):
                srcs = [os.path.realpath(os.path.expanduser(x)) for x in job_sources(j)]
                if any(sdir == x or sdir.startswith(x.rstrip("/") + "/") for x in srcs):
                    jobs.append((kind, j))
        if not jobs:
            self._result("♻ Restore the stack", False, f"No restic or borg job backs up {sdir}. Back it up first "
                         "(💾 Back up the compose files / folder… on this stack, or add the folder to a job).")
            return

        def picked(kind: str, j: dict) -> None:
            self._pick_restic_repo(j, "Restore it from which backup destination?",
                                   lambda idx: self._stack_restore_snaps(s, cli, compose, folders, kind, j, idx))
        if len(jobs) == 1:
            picked(*jobs[0])
        else:
            self._menu_fns(f"♻ {s['name']}: from which job's backups?",
                           [(job_title(k, j), (lambda k=k, j=j: picked(k, j))) for k, j in jobs])

    @work(thread=True, exclusive=True, group="stack-restore")
    def _stack_restore_snaps(self, s, cli, compose, folders, kind, job, idx) -> None:
        ctx = self._restic_ctx_for_job(job, idx) if kind == "restic" else self._engine_ctx(kind, job, idx)
        snaps, err = snap_list(ctx)
        if snaps is None:
            self.call_from_thread(self._result, "♻ Restore the stack", False, f"Couldn't list the backups: {err}")
            return
        snaps = sorted(snaps, key=lambda x: x.get("time", ""), reverse=True)[:40]
        self.call_from_thread(self._menu_fns, f"♻ {s['name']}: back to how it was on…", [
            (f"{x.get('time', '')[:16].replace('T', ' ')}   ({x.get('short_id') or x['id'][:12]})",
             (lambda x=x: self._stack_restore_plan(s, cli, compose, folders, kind, job, ctx, x))) for x in snaps])

    @work(thread=True, exclusive=True, group="stack-restore")
    def _stack_restore_plan(self, s, cli, compose, folders, kind, job, ctx, snap) -> None:
        # the backup holds each source as it was written (~/stacks/app — even when ~/stacks is a link): a folder
        # is restored under that name, or restic / borg would find nothing to restore and still report success
        # (a job of "/" stays "/" — stripped to "", realpath("") is the app's own folder: the whole backup was put
        # back over / with no paths given, while the screen said "0 folders")
        written = [os.path.expanduser(x).rstrip("/") or "/" for x in job_sources(job)]
        srcs = [(os.path.realpath(w), w) for w in written]

        def as_backed_up(f: str) -> str | None:
            for real, w in srcs:
                if f == real or f.startswith(real.rstrip("/") + "/"):
                    return (w.rstrip("/") + f[len(real.rstrip("/")):]) or "/"
            return None

        def cant_look(f: str, err: str) -> None:
            self.call_from_thread(self._result, "♻ Restore the stack", False, f"Couldn't look into that backup for {f}: "
                                  f"{(err or 'no answer').strip()[-200:]}\n\nNothing was changed. Try again.")
        covered = [as_backed_up(f) for f in folders if as_backed_up(f)]
        missing = [f for f in folders if not as_backed_up(f)]
        # (is it really in THIS backup? One made before the folder was added to the job: restic restores nothing for it, and ends "fine")
        for f in list(covered):
            typ, err = snap_entry(ctx, snap, f)
            if typ is None:      # (couldn't look isn't "not in it": the stack would start with that folder as it is now)
                cant_look(f, err)
                return
            if not typ:
                covered.remove(f)
                missing.append(f)
        names = {c["name"]: c.get("labels", {}).get("com.docker.compose.service", "") for c in s.get("containers") or []}
        dbs = []
        for k, j, st in db_dump_steps(self.state):
            if st["container"] in names:
                folder = os.path.expanduser(st["folder"]).rstrip("/")
                nodes, err = snap_ls(ctx, snap, folder)
                if err:      # (half a list could pick an older dump, an empty one "has no dump")
                    if snap_entry(ctx, snap, folder)[0] != "":
                        cant_look(folder, err)
                        return
                    nodes = []
                fs = sorted([n["path"] for n in nodes or [] if n["type"] == "file" and
                             is_dump_of(n["path"], st["container"], safety=False)], reverse=True)
                if fs:
                    dbs.append((st, fs[0], names[st["container"]]))
        self.call_from_thread(self._stack_restore_confirm, s, cli, compose, covered, missing, kind, ctx, snap, dbs)

    def _stack_restore_confirm(self, s, cli, compose, covered, missing, kind, ctx, snap, dbs) -> None:
        when = snap.get("time", "")[:16].replace("T", " ")
        q = shlex.quote
        if not covered:   # (never a restore with no paths: that's the whole backup, over /)
            self._result("♻ Restore the stack", False, f"None of {s['name']}'s folders are in that backup — nothing "
                         "was restored." + ("\n\nNot in it: " + ", ".join(missing) if missing else ""))
            return
        cmp = " ".join(q(x) for x in compose)
        cl = " ".join(q(x) for x in cli)
        lost = [compose[k + 1] for k, x in enumerate(compose[:-1]) if x == "-f" and not os.path.exists(compose[k + 1])]
        proj = compose[compose.index("-p") + 1] if "-p" in compose[:-1] else s["name"]
        down = f"{cmp} down"
        if lost:      # (compose can't stop it without its file — the very thing that's being brought back: by its label then)
            down = (f"(IDS=$({cl} ps -aq --filter label=com.docker.compose.project={q(proj)}) && "
                    f"{{ [ -z \"$IDS\" ] || {{ {cl} stop $IDS && {cl} rm $IDS; }}; }})")
        lines = ["set -o pipefail", f"echo 'Stopping {s['name']}'",
                 # still running (a hung container, no permission): restoring under a live database can damage it
                 f"{down} || {{ echo " + q(f"❌ Couldn't stop {s['name']} — nothing was restored.") + "; exit 1; }"]
        # files only half restored (no permission on a database folder, disk full…): the stack stays stopped —
        # starting a database on a mix of old and new files can damage it
        stop = (" || { echo " + q(f"❌ Restoring the files failed — {s['name']} stays stopped (its folders may be half "
                                   "restored). Check the output above, then run the restore again.") + "; exit 1; }")
        if kind == "restic":
            lines.append(shlex.join(restic_ctx_cmd(ctx, "restore", snap["id"], "--target", "/",
                                                   *[a for f in covered for a in ("--include", restic_literal(f))])) + stop)
        else:
            env = ["env"] + [f"{k}={v}" for k, v in ctx.get("envd", {}).items()]
            lines.append("( cd / && " + shlex.join(env + ["borg", "extract", f"{ctx['repo']}::{snap['id']}",
                                                         *[f.lstrip("/") for f in covered]]) + " )" + stop)
        for st, path, svc in dbs:
            tmp = os.path.join(tempfile.mkdtemp(prefix="bm-stackdb-"), f"{dump_prefix(st['container'])}.sql.gz")
            if kind == "restic":
                get = shlex.join(restic_ctx_cmd(ctx, "dump", snap["id"], path)) + f" > {q(tmp)}"
            else:
                env = ["env"] + [f"{k}={v}" for k, v in ctx.get("envd", {}).items()]
                get = shlex.join(env + ["borg", "extract", "--stdout", f"{ctx['repo']}::{snap['id']}",
                                        path.lstrip("/")]) + f" > {q(tmp)}"
            # only a dump that came out whole is loaded (a cut-off one would drop the databases, then load part)
            lines += [f"if {get} && gzip -t {q(tmp)} 2>/dev/null; then"]
            if svc:
                # (until it answers: a database starting on a fresh, empty folder takes a while — a fixed wait
                # loaded nothing on a slow computer)
                wait = (f"for _ in $(seq 1 60); do {cl} exec {q(st['container'])} pg_isready -q 2>/dev/null && break; "
                        "sleep 2; done" if st["type"] == "postgres" else "sleep 15")
                lines += [f"    echo 'Starting only the database ({svc}) to load its dump'",
                          f"    {cmp} up -d {q(svc)} || RC=$?", "    " + wait]
            lines += ["    " + db_load_bash(cli, st["container"], st["type"], st.get("user") or "", tmp) + " || RC=$?",
                      "else",
                      "    echo " + q(f"❌ Couldn't get {st['container']}'s dump out of the backup whole — its database "
                                    "was not loaded (the restored files are in place).") + "; RC=1",
                      "fi",
                      f"rm -f {q(tmp)}"]
        lines += [f"echo 'Starting {s['name']}'", f"{cmp} up -d || RC=$?", 'exit "${RC:-0}"']
        body = (f"Puts [bold]{s['name']}[/bold] back the way it was on [bold]{when}[/bold]:\n"
                f"1. stops it ({' '.join(compose[:2])} down)\n"
                f"2. restores {len(covered)} folder(s) from that backup:\n" + "\n".join(f"     {f}" for f in covered) +
                ("\n3. loads " + ", ".join(f"{st['container']}'s database ({os.path.basename(p)})" for st, p, _s in dbs)
                 + " from the same backup" if dbs else "\n3. (no database dump of this stack in that backup)") +
                "\n4. starts it again" +
                (f"\n\nNot in that job's backups (left as they are): {', '.join(missing)}" if missing else "") +
                ("\n\n⚠️ Its compose files couldn't be read (gone, or a setting missing from its .env), so only "
                 "what's running is known: if its folder was lost, restore the folder first, then run this again "
                 "to load its database." if s.get("layout_unread") else "") +
                "\n\nFiles added since then are kept; files that existed then are overwritten. Named Docker volumes "
                "are only restored if their folder is in the backup.")

        def run() -> None:
            ok = self._run_terminal_steps([["bash", "-c", "\n".join(lines)]], f"♻ Restoring {s['name']} to {when}")
            log_activity("Restore", f"Stack {s['name']} restored to {when}" + ("" if ok else " (problems)"))
            self._result("♻ Stack restore", ok, f"{s['name']} is back to {when} and running." if ok else
                         "Something went wrong — see the terminal output above.")
        self._confirm(f"♻ Restore {s['name']} to {when}?", body.replace("[bold]", "").replace("[/bold]", ""),
                      "♻ Restore it", run)

    def _also_new_password(self, kind: str, repo: str, new: str, done_files: set[str]) -> list[str]:
        """Other jobs on the SAME repository with a password file of their own (a second job, an imported one): they
        get the new password too — with the old one removed from the repository, they'd stop working. Returns notes."""
        notes = []
        for k2, j2 in all_jobs(self.state):
            if k2 != kind:
                continue
            for r2 in restic_repos(j2):
                f2 = os.path.expanduser(r2.get("password_file") or "")
                if not f2 or f2 in done_files or repo_key(r2["repo"]) != repo_key(repo):
                    continue
                done_files.add(f2)
                other = [job_title(k3, j3) for k3, j3 in all_jobs(self.state) if k3 in ("restic", "borg", "kopia", "tar")
                         for r3 in restic_repos(j3) if os.path.expanduser(r3.get("password_file") or "") == f2
                         and (k3 == "tar" or repo_key(r3["repo"]) != repo_key(repo))]
                # the same file opens another repository (or an encrypted tar job's archives) too: changing it would lock that out
                if other:
                    notes.append(f"⚠️ {job_title(k2, j2)} uses the same repository, but its password file {f2} also "
                                 f"opens other backups ({', '.join(dict.fromkeys(other))}) — not changed. Give "
                                 f"{job_title(k2, j2)} a password file of its own with the new password.")
                    continue
                try:
                    if os.path.exists(f2):
                        keep = f"{f2}.old-{time.strftime('%Y%m%d-%H%M%S')}"
                        shutil.copy2(f2, keep)
                        os.chmod(keep, 0o600)
                    fd = os.open(f2, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
                    with os.fdopen(fd, "w") as fh:
                        fh.write(new + "\n")
                    notes.append(f"✅ {job_title(k2, j2)} uses the same repository: its password file {f2} updated too")
                except OSError as e:
                    notes.append(f"⚠️ {job_title(k2, j2)} uses the same repository, but {f2} couldn't be updated "
                                 f"({e.strerror or e}) — put the new password in it yourself")
        if kind == "restic":   # Backrest plans on it (root's password files)
            for plan in self.state.get("backrest_jobs", []):
                for d in br_dests(plan):
                    f2 = str(BR_SECRET_DIR / d["name"]) + ".pass"
                    if f2 in done_files or repo_key(d.get("uri", "")) != repo_key(repo):
                        continue
                    done_files.add(f2)
                    ok, err = _sudo_install_bytes((new + "\n").encode(), Path(f2), 0o600)
                    notes.append(f"✅ Backrest plan {d.get('plan_id') or d['name']} uses it too: {f2} updated" if ok else
                                 f"⚠️ Backrest plan {d.get('plan_id') or d['name']} uses it too, but {f2} couldn't be "
                                 f"updated ({err}) — ⚙️ change its password there")
        return notes

    # ----- 🔒 immutable / append-only cloud copies -----
    def _immutable_pick(self) -> None:
        items = []
        for j in self.state.get("restic_jobs", []):
            for i, r in enumerate(restic_repos(j)):
                if r["repo"].startswith(("/", "~")):
                    continue
                items.append((f"{'🔒 ' if r.get('append_only') else ''}{j['name']}: {_no_login(r['repo'])}",
                              (lambda j=j, i=i: self._immutable_guide(j, i))))
        items.append(("🏠 Or: your own append-only server on one of your machines (no cloud account)…",
                      self._srv_rest_new))
        self._menu_fns("🔒 Which cloud / server copy should become undeletable?", items)

    def _immutable_guide(self, job: dict, i: int) -> None:
        r = restic_repos(job)[i]
        repo = r["repo"]
        spec = repo[len("rclone:"):] if repo.startswith("rclone:") else repo
        head = spec.split(":", 1)[0] if ":" in spec else ""
        rtype = head if head in ("s3", "b2", "sftp", "rest") else remote_type(head)
        where = spec.split(":", 1)[1] if ":" in spec else ""
        if not repo.startswith("rclone:"):      # (restic's own way: s3:https://server/bucket/…, b2:bucket:folder)
            if head == "s3":
                where = re.sub(r"^https?://", "", where).strip("/").partition("/")[2]
            where = where.split(":")[0]
        bucket = where.strip("/").split("/")[0] or "YOUR-BUCKET"
        shown = _no_login(repo)
        guides = {
            "b2": (f"Backblaze B2 — bucket '{bucket}':\n"
                   "1. In the B2 web console: Buckets › your bucket › Object Lock: enable it (only possible on new "
                   "buckets — or make a new bucket with it on), default retention e.g. 30 days.\n"
                   "2. App Keys › Add a New Application Key, for this bucket only, WITHOUT 'deleteFiles', e.g.:\n"
                   f"     b2 key create --bucket {bucket} backup-no-delete listBuckets,listFiles,readFiles,writeFiles\n"
                   "3. Put that key into this destination's rclone remote (Remotes › Edit).\n"
                   "4. A lifecycle rule ('keep prior versions for N days') cleans up old data by itself."),
            "s3": (f"S3 (AWS / Wasabi / MinIO / IDrive e2…) — bucket '{bucket}':\n"
                   "1. Create the bucket with Object Lock ON and versioning ON (most providers can't add Object "
                   "Lock later); default retention e.g. 30 days, Governance mode.\n"
                   "2. Make an access key whose policy allows s3:PutObject, s3:GetObject and s3:ListBucket — but "
                   "not s3:DeleteObject / s3:DeleteObjectVersion / s3:PutBucket*.\n"
                   "3. Use that key for this destination (Remotes › Edit).\n"
                   "4. A lifecycle rule expires old versions after the lock period."),
            "rest": ("A server you control (the strongest: there's no cloud account to steal):\n"
                     "1. On the server: rest-server --append-only --path /srv/restic   (or with rclone: "
                     "rclone serve restic --append-only /srv/restic)\n"
                     "2. Point this destination at rest:http://SERVER:8000/ — backups can be added, never deleted.\n"
                     "3. Prune on the server itself (a timer there running restic forget --prune), so the server "
                     "decides what's old — not a computer that could be compromised."),
        }
        key = "b2" if rtype == "b2" else ("rest" if rtype in ("rest", "sftp") else "s3")
        text = (f"🔒 {job['name']} → {shown}\n\nAn undeletable copy can only be added to: ransomware, or someone with "
                "your passwords, can't delete or encrypt your old backups there.\n\n" + guides[key] +
                "\n\nThen tell backupmanager it can't delete there: it stops pruning that destination (the "
                "provider's own rules remove old data), so backups don't fail on a forbidden delete.")
        now = bool(r.get("append_only"))

        def toggle() -> None:
            if i == 0:
                job["append_only"] = not now
            else:
                job["extra_repos"][i - 1]["append_only"] = not now
            save_state(self.state)
            ok, msg = generate_restic_backup_files(job, self.state)
            self._result("🔒 Undeletable copy", ok, (f"{shown} is now append-only: backups are added there, never "
                                                     "pruned from here." if not now else
                                                     f"{shown} is pruned normally again.") if ok else msg)
        self.push_screen(ResticSnapshotsModal(f"🔒 Undeletable copy — {job['name']}", text),
                         lambda _r=None: self._menu_fns(f"🔒 {shown}", [
                             (("🔓 It's no longer append-only — prune it normally again" if now else
                               "🔒 Done — it's append-only now: stop pruning it from here"), toggle),
                             ("Not yet", lambda: None)]))

    # ----- 🔍 what changed between two backups -----
    def _diff_backups(self, kind: str, job: dict) -> None:
        if kind not in ("restic", "borg", "kopia", "backrest"):
            self._result("🔍 Compare backups", False, "Comparing works for restic, borg and kopia backups.")
            return
        if kind == "backrest":
            if not self._prime_sudo():
                return
            self._br_pick_dest(job, "Compare backups in which destination?", lambda c: self._diff_pick(kind, job, c))
            return
        self._pick_restic_repo(job, "Compare backups in which destination?", lambda idx: self._diff_pick(
            kind, job, self._restic_ctx_for_job(job, idx) if kind == "restic" else self._engine_ctx(kind, job, idx)))

    @work(thread=True, exclusive=True, group="diff")
    def _diff_pick(self, kind: str, job: dict, ctx: dict) -> None:
        snaps, err = snap_list(ctx)
        if not snaps or len(snaps) < 2:
            self.call_from_thread(self._result, "🔍 Compare backups", False,
                                  err or "There need to be at least two backups to compare.")
            return
        snaps = sorted(snaps, key=lambda x: x.get("time", ""), reverse=True)[:60]
        opts = [(f"{x.get('time', '')[:16].replace('T', ' ')}   ({x.get('short_id') or x['id'][:12]})", str(i))
                for i, x in enumerate(snaps)]

        def go(v: dict | None) -> None:
            if v:
                a, b = snaps[int(v["old"])], snaps[int(v["new"])]
                if a.get("time", "") > b.get("time", ""):
                    a, b = b, a
                self._diff_run(kind, ctx, a, b)
        self.call_from_thread(self.push_screen, FormModal("🔍 What changed between two backups", [
            {"kind": "select", "id": "old", "label": "Older backup:", "options": opts, "value": "1"},
            {"kind": "select", "id": "new", "label": "Newer backup:", "options": opts, "value": "0"},
            {"kind": "note", "value": "[dim]+ added · - removed · M changed (contents) · T type changed[/dim]"},
        ], "Compare", "primary"), go)

    @work(thread=True, exclusive=True, group="diff")
    def _diff_run(self, kind: str, ctx: dict, a: dict, b: dict) -> None:
        self.call_from_thread(self.set_status, "🔍 Comparing the two backups…")
        if kind in ("restic", "backrest"):
            cmd, env = restic_ctx_cmd(ctx, "diff", a["id"], b["id"]), None
        elif kind == "borg":
            cmd = ["borg", "diff", f"{ctx['repo']}::{a['id']}", b["id"]]
            env = {**os.environ, **ctx.get("envd", {})}
        else:
            cmd = ["kopia", "diff", a.get("root", a["id"]), b.get("root", b["id"])]   # (never --files: it shows what's IN your files)
            env = {**os.environ, **ctx.get("envd", {})}
        try:
            res = subprocess.run(cmd, capture_output=True, text=True, errors="replace", timeout=3600, env=env)
            out = (res.stdout or "") + (("\n" + res.stderr) if res.returncode and res.stderr else "")
        except (OSError, subprocess.TimeoutExpired) as e:
            out = str(e)
        lines = [ln for ln in out.splitlines() if kind != "kopia" or not ln.startswith("{")]   # (Kopia ends with its totals as JSON)
        counts = {"+": 0, "-": 0, "M": 0}
        for ln in lines:
            if kind == "kopia":
                t = {"added": "+", "removed": "-", "changed": "M"}.get(ln.split(" ")[0], "")
            else:
                t = ln.strip()[:1] if kind != "borg" else ("+" if ln.startswith("added") else "-" if
                                                            ln.startswith("removed") else "M" if ln.strip() else "")
            if t in counts:
                counts[t] += 1
        head = (f"{a.get('time', '')[:16].replace('T', ' ')}  →  {b.get('time', '')[:16].replace('T', ' ')}\n"
                f"➕ {counts['+']} added · ➖ {counts['-']} removed · ✏️ {counts['M']} changed\n\n")
        body = "\n".join(lines[:5000]) + (f"\n… and {len(lines) - 5000} more lines" if len(lines) > 5000 else "")
        self.call_from_thread(self._show_text, "🔍 What changed", head + (body or "No differences."))

    # ----- 🔑 change a repository's password -----
    def _borg_key_export(self, job: dict) -> None:
        """Borg keeps its key inside the repository: if that part is damaged, the backups can't be opened even with
        the right password. A copy elsewhere (it's protected by the password) prevents that."""
        def go(idx: int) -> None:
            ctx = self._engine_ctx("borg", job, idx)
            repo = ctx["repo"]
            self.set_status(f"⏳ Exporting the key of {repo}…")

            def work() -> None:
                env = {**os.environ, **ctx["envd"]}
                try:
                    r = subprocess.run(["borg", "key", "export", "--paper", "::"], capture_output=True, text=True,
                                       timeout=120, env=env)
                    out, rc = (r.stdout or r.stderr), r.returncode
                except (OSError, subprocess.TimeoutExpired) as e:
                    out, rc = str(e), 1
                self.call_from_thread(done, rc, out, repo, idx)
            self.run_worker(work, thread=True, group="borg-key")

        def done(rc: int, out: str, repo: str, idx: int) -> None:
            marks = job.get("key_exported") if isinstance(job.get("key_exported"), dict) else {}
            if rc != 0 and "unencrypted" in out.lower():
                marks[str(idx)] = {"repo": repo, "unencrypted": True}
                job["key_exported"] = marks
                save_state(self.state)
                self._result("📤 Borg key", True, f"{repo} isn't encrypted, so it has no key to export.")
                return
            if rc != 0:
                self._result("📤 Borg key", False, Redactor()(out.strip()[-600:]))
                return
            many = len(restic_repos(job)) > 1
            path = Path.home() / (f"backupmanager-borg-key-{job['name']}" + (f"-{idx}" if many else "") +
                                  f"-{time.strftime('%Y-%m-%d')}.txt")
            try:
                fd = os.open(path, os.O_WRONLY | os.O_CREAT | os.O_TRUNC | getattr(os, "O_NOFOLLOW", 0), 0o600)
                os.fchmod(fd, 0o600)               # (an existing file keeps its old mode otherwise)
                with os.fdopen(fd, "w") as fh:
                    fh.write(f"Borg repository key for {repo} (job {job['name']}), exported "
                             f"{time.strftime('%Y-%m-%d')}.\nRestore it with:  borg key import --paper <repository>\n"
                             "It's protected by the repository password — keep both, apart.\n\n" + out)
            except OSError as e:
                self._result("📤 Borg key", False, f"Couldn't save it: {e}")
                return
            marks[str(idx)] = {"repo": repo, "date": time.strftime("%Y-%m-%d")}
            job["key_exported"] = marks
            save_state(self.state)
            log_activity("Backup", f"Exported the Borg key of {job['name']}", str(path))
            self._result("📤 Borg key", True,
                         f"Saved to {path} (only you can read it).\n\nPrint it or put it in your password manager, "
                         "and keep it somewhere other than this computer and the backup drive. If the repository's "
                         "own copy of the key is ever damaged, 'borg key import --paper' with this text and your "
                         "password opens the backups again.")
        self._pick_restic_repo(job, "Export the key of which repository?", go)

    def _change_repo_password(self, kind: str, job: dict) -> None:
        if kind not in ("restic", "borg", "kopia", "backrest"):
            self._result("🔑 Change password", False, "This works for restic, borg, kopia and Backrest jobs.")
            return
        if kind == "backrest":
            if self._prime_sudo():   # its repository and password file belong to root
                self._change_repo_password_form(kind, job, 1)
            return
        self._pick_restic_repo(job, "Change the password of which repository?",
                               lambda idx: self._change_repo_password_form(kind, job, idx))

    def _change_repo_password_form(self, kind: str, job: dict, idx: int) -> None:
        repo = job["uri"] if kind == "backrest" else restic_repos(job)[idx - 1]["repo"]
        br_note = ("\n[yellow]Backrest itself may still use this repository with the OLD password (it's in "
                   "Backrest's own settings). Keep the old one working unless Backrest no longer runs this plan — "
                   "or change it in Backrest too (Repositories › edit) afterwards.[/yellow]") if kind == "backrest" else ""
        fields = [
            {"kind": "note", "value": f"[bold]{_no_login(repo)}[/bold]\nThe new password is added and tested first; only then is "
                                      "the old one removed and the password file updated (the old file is kept, "
                                      "private, as a dated copy). No backup is touched." + br_note},
            {"kind": "select", "id": "how", "label": "New password:", "value": "gen",
             "options": [("Make a strong one for me (shown once — save it)", "gen"), ("I'll type it", "mine")]},
            {"kind": "input", "id": "p1", "label": "New password (if typing — 12+ characters):", "password": True,
             "value": ""},
            {"kind": "input", "id": "p2", "label": "Again:", "password": True, "value": ""},
        ]
        if kind in ("restic", "backrest"):
            fields.append({"kind": "checkbox", "id": "drop", "value": kind != "backrest",
                           "label": "Remove the old password from the repository (unticked: both work)"})

        def validate(v: dict) -> str | None:
            if v["how"] == "mine":
                if len(v["p1"]) < 12:
                    return "Use at least 12 characters (or let it make one)."
                if v["p1"] != v["p2"]:
                    return "The two passwords don't match."
            return None

        def go(v: dict | None) -> None:
            if not v:
                return
            new = v["p1"] if v["how"] == "mine" else secrets.token_urlsafe(24)
            self._change_repo_password_run(kind, job, idx, new, v["how"] == "gen", bool(v.get("drop", True)))
        self.push_screen(FormModal("🔑 Change the repository password", fields, "Change it", "warning", validate), go)

    @work(thread=True, exclusive=True, group="repo-password")
    def _change_repo_password_run(self, kind: str, job: dict, idx: int, new: str, show: bool,
                                  drop: bool = True) -> None:
        if kind == "backrest":
            r = {"repo": job["uri"], "password_file": str(BR_SECRET_DIR / job["name"]) + ".pass"}
        else:
            r = restic_repos(job)[idx - 1]
        pf = os.path.expanduser(r.get("password_file") or str(RESTIC_SECRETS_DIR / f"{job['name']}.pass"))
        log = []
        changed = []   # (set once the repository opens with the new password: from then on it's never lost)
        drop_old = []  # (restic: the old key goes only after the new password is saved in the job's file)

        def done(ok: bool, msg: str) -> None:
            self.call_from_thread(self._result, "🔑 Change password", ok, msg + ("\n\n" + "\n".join(log) if log else ""))

        def remove_old(ctx: dict, old_id: str) -> None:
            rc, out = _run_quiet(restic_ctx_cmd(ctx, "key", "remove", old_id, "--password-file", tmp), timeout=300)
            log.append("✅ old password removed" if rc == 0 else f"⚠️ the old password couldn't be removed "
                       f"(both work for now): {out.strip()[-200:]}")
        # (on the disk, among your other passwords, BEFORE the repository changes: with the terminal closed or the power
        # gone half-way, a password the app made up was nowhere but in memory — nobody could open the backups again)
        RESTIC_SECRETS_DIR.mkdir(mode=0o700, parents=True, exist_ok=True)
        fd, tmp = tempfile.mkstemp(prefix=f"new-password-{sanitize_slug(str(job.get('name') or 'job'))}-", suffix=".pass",
                                   dir=RESTIC_SECRETS_DIR)
        kept = []      # (filled once the job's own file has it)
        try:
            with os.fdopen(fd, "w") as fh:
                fh.write(new + "\n")
                fh.flush()
                os.fsync(fh.fileno())
            os.chmod(tmp, 0o600)
            if kind in ("restic", "backrest"):
                ctx = self._restic_ctx_for_br(job) if kind == "backrest" else self._restic_ctx_for_job(job, idx)
                rc, out = _run_quiet(restic_ctx_cmd(ctx, "key", "list", "--json"), timeout=300)
                try:
                    old_id = next(k["id"] for k in json.loads(out[out.index("["):]) if k.get("current"))
                except (ValueError, StopIteration):
                    return done(False, f"Couldn't read the repository's keys (is it reachable?):\n{out.strip()[-400:]}")
                rc, out = _run_quiet(restic_ctx_cmd(ctx, "key", "add", "--new-password-file", tmp), timeout=300)
                if rc != 0:
                    return done(False, f"Adding the new password failed — nothing changed:\n{out.strip()[-400:]}")
                log.append("✅ new password added")
                rc, out = _run_quiet(restic_ctx_cmd(ctx, "cat", "config", "--password-file", tmp), timeout=300)
                if rc != 0:
                    return done(False, "The new password was added but doesn't open the repository — the old one "
                                       f"still works and was kept:\n{out.strip()[-300:]}")
                log.append("✅ new password opens the repository")
                changed.append(True)
                if drop:
                    drop_old.append((ctx, old_id))
                else:
                    log.append(f"ℹ️ the old password still works too (remove it later: restic key remove {old_id})")
            elif kind == "borg":
                ctx = self._engine_ctx("borg", job, idx)
                env = {**os.environ, **ctx.get("envd", {}), "BORG_NEW_PASSPHRASE": new}
                res = subprocess.run(["borg", "key", "change-passphrase", ctx["repo"]], capture_output=True, text=True,
                                     env=env, timeout=600)
                if res.returncode != 0:
                    return done(False, f"borg couldn't change it — nothing changed:\n{(res.stderr or '')[-400:]}")
                changed.append(True)
                env2 = {**os.environ, **ctx.get("envd", {}), "BORG_PASSPHRASE": new}
                env2.pop("BORG_PASSCOMMAND", None)
                ok = subprocess.run(["borg", "info", ctx["repo"]], capture_output=True, env=env2, timeout=600).returncode == 0
                log.append("✅ passphrase changed" + (" and tested" if ok else " (⚠️ the test with it failed)"))
                if isinstance(job.get("key_exported"), dict):      # an exported key needs the OLD password now
                    job["key_exported"].pop(str(idx), None)
            else:
                ctx = self._engine_ctx("kopia", job, idx)
                # the new password through the environment (KOPIA_NEW_PASSWORD), never on the command line
                env = {**os.environ, **ctx.get("envd", {}), "KOPIA_NEW_PASSWORD": new}
                res = subprocess.run(["kopia", "repository", "change-password"],
                                     capture_output=True, text=True, env=env, timeout=600, stdin=subprocess.DEVNULL)
                if res.returncode != 0:
                    return done(False, f"kopia couldn't change it — nothing changed:\n{(res.stderr or '')[-400:]}")
                changed.append(True)
                log.append("✅ password changed")
            if kind == "backrest":
                stamp = time.strftime('%Y%m%d-%H%M%S')
                # every destination on this repository — also ones merged into another plan (each has its own
                # password file)
                plans = [d2 for j2 in self.state.get("backrest_jobs", []) for d2 in br_dests(j2)
                         if d2.get("uri") == job["uri"]]
                # your own restic jobs on it (the plans' own files are updated just below)
                also = self._also_new_password("restic", job["uri"], new,
                                               {str(BR_SECRET_DIR / d2["name"]) + ".pass" for d2 in plans})
                log += also
                if any(n.startswith("⚠️") for n in also):   # (a job still has only the old one: it stays valid)
                    drop_old.clear()
                for j2 in plans:
                    f2 = Path(str(BR_SECRET_DIR / j2["name"]) + ".pass")
                    subprocess.run(["sudo", "-n", "cp", "-p", str(f2), f"{f2}.old-{stamp}"], capture_output=True)
                    ok2, err2 = _sudo_install_bytes((new + "\n").encode(), f2, 0o600)
                    log.append(f"✅ password file updated: {f2}" if ok2 else f"❌ {f2}: {err2}")
                    if not ok2:   # (a plan's file still has the old one: never take the old key away from it)
                        drop_old.clear()
                if not any(x.startswith("❌") for x in log):
                    kept.append(True)
                for c2, old2 in drop_old:
                    remove_old(c2, old2)
                log_activity("Security", f"Password changed for {_no_login(r['repo'])} ({job_title(kind, job)})")
                return done(True, (f"New password for {_no_login(r['repo'])}:\n\n    {new}\n\nSave it NOW (password "
                                   "manager or paper).\n" if show else f"{_no_login(r['repo'])} now uses your new password.\n") +
                            (f"{len(plans)} migrated plan(s) on this repository use it now. " if len(plans) > 1 else "") +
                            ("Backrest itself still has the OLD password — it keeps working, since the old one "
                             "wasn't removed. " if not drop else
                             "If Backrest still runs this repository, change its password there too. ") +
                            "Make a new 🧾 Disaster-Recovery Sheet if you keep a printed one.")
            # the password file: keep the old one (private) and write the new one
            shared = [j2["name"] for k2, j2 in all_jobs(self.state) if k2 in ("restic", "borg", "kopia", "tar")
                      for r2 in restic_repos(j2) if os.path.expanduser(r2.get("password_file") or "") == pf
                      and (r2["repo"] != r["repo"] or k2 == "tar")]     # (an encrypted tar job keeps the old one)
            target = pf
            fd2 = None
            if shared:   # another repository uses the same file with the old password: give this one its own file
                # (a NEW file, never one that exists — another job's password file is never overwritten)
                fd2, target = new_secret_file(Path(pf).parent, f"{job['name']}-{idx}", ".pass")
                if idx == 1:
                    job["password_file"] = target
                else:
                    job["extra_repos"][idx - 2]["password_file"] = target
                save_state(self.state)
                self._regenerate_job(kind, job)
            if fd2 is None:
                if os.path.exists(target):
                    keep = f"{target}.old-{time.strftime('%Y%m%d-%H%M%S')}"
                    shutil.copy2(target, keep)
                    os.chmod(keep, 0o600)
                fd2 = os.open(target, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
            with os.fdopen(fd2, "w") as fh:
                fh.write(new + "\n")
                fh.flush()
                os.fsync(fh.fileno())
            kept.append(True)
            log.append(f"✅ password file updated: {target}" + (f" (its own now — {', '.join(shared)} keep(s) {pf})"
                                                                if shared else ""))
            # (every other job on this repository gets the new password BEFORE the old key goes — B7's order for
            # them too: one that couldn't be updated still opens it with the old one)
            # (moved to a file of its own: the old file isn't "done" — other jobs on THIS repository that use it are
            # found and said, since it opens another repository too, and keep the old key valid below)
            also = self._also_new_password(kind, r["repo"], new, {target} if target != pf else {pf})
            log += also
            kept_old = bool(drop_old) and any(n.startswith("⚠️") for n in also)
            if kept_old:   # (one of them still has only the old password: taking it away would lock that job out)
                drop_old.clear()
                log.append("ℹ️ The old password still opens this repository too — a job above has only the old one. "
                           "Give it the new password, then change the password again to remove the old one.")
            for c2, old2 in drop_old:
                remove_old(c2, old2)
            log_activity("Security", f"Password changed for {_no_login(r['repo'])} ({job_title(kind, job)})")
            done(True, (f"New password for {_no_login(r['repo'])}:\n\n    {new}\n\nSave it NOW (password manager or "
                        "paper)" + (" — the old one still opens it too, for the job that couldn't be updated.\n"
                                    if kept_old else " — the old one no longer opens this repository.\n") if show else
                        f"{_no_login(r['repo'])} now uses your new password.\n") +
                 "Make a new 🧾 Disaster-Recovery Sheet if you keep a printed one.")
        except Exception as e:  # noqa: BLE001
            # (the repository already takes the new password but the job's file may not have it: it's shown, or
            # it would be lost — with the old one removed nobody could open the backups)
            done(False, f"Stopped: {e}" + (f"\n\nThe repository already uses the NEW password — save it now:\n\n"
                                           f"    {new}\n\nThen put it in the job's password file ({pf})."
                                           if changed else ""))
        finally:
            if kept or not changed:      # (else the only place the new password is written down: the Doctor names it)
                with contextlib.suppress(OSError):
                    os.unlink(tmp)

    # ----- 🚀 first-run guide -----
    def _firstrun_maybe_offer(self) -> None:
        if "PYTEST_CURRENT_TEST" in os.environ or self.state.get("firstrun_offered") or \
                getattr(self, "_welcome_pending", False) or "restic" not in (self.state.get("plugins_enabled") or []):
            return
        if any(j for _k, j in all_jobs(self.state)) or self.state.get("syncs"):
            return
        self.state["firstrun_offered"] = True
        save_state(self.state)
        self._menu_fns("🚀 Welcome — no backups yet", [
            ("🚀 Set up my first backup (a short guide)", self._firstrun_guide),
            ("Not now — I'll look around (it's on the Home page any time)", lambda: None)])

    # ----- 🔐 backup security check -----
    def _sec_refresh(self) -> None:
        try:
            self.query_one("#sec-summary", Label).update("⏳ Checking every backup…")
        except Exception:
            return
        self._sec_worker()

    @work(thread=True, exclusive=True, group="seccheck")
    def _sec_worker(self) -> None:
        try:
            rows = sec_checks(self.state)
        except Exception as e:  # noqa: BLE001 — (one odd job must not end the whole app)
            rows = [{"sev": "❌", "kind": "", "ref": None, "job": "Security check", "what": f"the check itself failed: {e}",
                     "why": "The rest wasn't looked at, so this says nothing about your backups.",
                     "fix": "Make a debug report: Setup Doctor › 🐞 Debug Report", "action": ""}]
        self.call_from_thread(self._sec_show, rows)

    def _sec_show(self, rows: list[dict]) -> None:
        self.sec_rows = rows
        try:
            t = self.query_one("#sec-table", DataTable)
        except Exception:
            return
        t.clear()
        for r in rows:
            mark = "  🔧" if r["action"].split(":")[0] in SEC_SAFE_ACTIONS else ""
            t.add_row(r["sev"], r["job"][:34], r["what"][:80], r["fix"][:70] + mark)
        if not rows:
            t.add_row(*(("○", "", "No backups yet — 🚀 Set Up a Backup (Home page) — then this checks it.", "")
                        if not all_jobs(self.state) else
                        ("✅", "", "Nothing missing — every recommended safeguard is in place.", "")))
        n = {k: sum(r["sev"] == k for r in rows) for k in ("❌", "⚠️", "ℹ️", "💡")}
        safe = sum(r["action"].split(":")[0] in SEC_SAFE_ACTIONS for r in rows)
        self.query_one("#sec-summary", Label).update(
            f"❌ {n['❌']} serious · ⚠️ {n['⚠️']} recommended · ℹ️ {n['ℹ️']} worth knowing · 💡 {n['💡']} optional"
            + (f"   —   🔧 {safe} can be fixed from here in one go (🔧 Fix the Simple Ones)" if safe else ""))

    def _sec_row_menu(self) -> list:
        r = self._table_row("sec-table", getattr(self, "sec_rows", []))
        if not r:
            return []
        items = [("📖 Why this matters", lambda: self._show_text(
            f"{r['sev']} {r['what']}", f"{r['job']}\n\n{r['what']}\n\nWhy: {r['why']}\n\nFix: {r['fix']}"))]
        if r["action"]:
            items.insert(0, (f"🔧 {r['fix']}", lambda: self._sec_do(r)))
        return items

    def _sec_do(self, r: dict) -> None:
        act, kind, job = r["action"], r["kind"], r["ref"]
        if act.split(":")[0] in SEC_SAFE_ACTIONS:
            def w() -> None:
                ok, msg = sec_apply(self.state, r)
                log_activity("Security", f"Security check fix: {r['what']}", msg)
                self.call_from_thread(self._result, "🔐 Security check", ok, msg)
                self.call_from_thread(self._sec_refresh)
            if act.startswith(("check", "drill")) and kind == "backrest" and not self._prime_sudo():
                return
            self.run_worker(w, thread=True, group="seccheck-fix")
            return
        if act == "dests":
            self._open_destinations(kind, job)
        elif act == "crypt-tar":
            self._crypt_offer_backup("tar", job)
        elif act == "crypt-sync":
            self._crypt_offer_sync(job)
        elif act == "edit":
            self._switch_to_view("view-tar")
            self.set_status(f"Select '{job['name']}' and press ✏️ Edit — tick Encrypt.")
        elif act == "notify":
            self._switch_to_view("view-notify")
            self._notify_config()
        elif act == "cfgbak":
            self._switch_to_view("view-cfgbak")
        elif act == "sheet":
            self._recovery_sheet_make()
        elif act == "guide-rclone":
            self._show_text("🔐 Encrypting rclone.conf", RCLONE_ENCRYPT_GUIDE)
        elif act == "immutable":
            self._switch_to_view("view-ransom")

    def _sec_fix_simple(self) -> None:
        rows = [r for r in getattr(self, "sec_rows", []) if r["action"].split(":")[0] in SEC_SAFE_ACTIONS]
        if not rows:
            self._result("🔐 Security check", True, "Nothing left that can be fixed in one go — open the others "
                         "(Enter) for their steps.")
            return
        if any(r["kind"] == "backrest" for r in rows) and not self._prime_sudo():
            rows = [r for r in rows if r["kind"] != "backrest"]

        def go() -> None:
            def w() -> None:
                res = []
                for r in rows:
                    ok, msg = sec_apply(self.state, r)
                    res.append(("✅ " if ok else "❌ ") + msg)
                log_activity("Security", f"Security check: {len(rows)} fix(es) applied", "\n".join(res))
                self.call_from_thread(self._result, "🔧 Fixed", all(x.startswith("✅") for x in res), "\n".join(res))
                self.call_from_thread(self._sec_refresh)
            self.run_worker(w, thread=True, group="seccheck-fix")
        self._confirm("🔧 Fix the simple ones?", "These change only things on this computer (file permissions, "
                      "scheduled checks and drills, the overdue-alert timer, rewriting job scripts):\n\n" +
                      "\n".join(f"• {r['job']}: {r['fix']}" for r in rows) +
                      "\n\nNothing is deleted and no cloud settings change. Each one can be switched off again on "
                      "its job's page.", "🔧 Fix them", go, variant="primary")

