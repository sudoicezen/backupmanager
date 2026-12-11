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
            q = shlex.quote
            cl = " ".join(q(x) for x in cli)
            folder = os.path.expanduser(st.get("folder") or "~")
            # a dump cut short (the connection dropped) would drop the databases and then load only part of them
            lines = ["set -o pipefail",
                     f"gzip -t {q(dump)} 2>/dev/null || {{ echo '!!! The dump is damaged or incomplete — nothing was "
                     "changed.'; exit 1; }}"]
            if v.get("safety"):
                user = st.get("user") or ("postgres" if st["type"] == "postgres" else "root")
                if st["type"] == "postgres":
                    dump_cmd = f"{cl} exec {q(c)} pg_dumpall --clean --if-exists --username={q(user)}"
                else:
                    dump_cmd = (f"{cl} exec {q(c)} sh -c " + q('D=$(command -v mariadb-dump || command -v mysqldump); '
                                'MYSQL_PWD="${MYSQL_ROOT_PASSWORD:-$MARIADB_ROOT_PASSWORD}" exec "$D" --all-databases '
                                '--single-transaction -uroot'))
                safe = f"{folder}/{dump_prefix(c)}-before-restore-$(date +%Y-%m-%d_%H%M%S).sql.gz"
                lines += [f"mkdir -p {q(folder)}", f'S="{safe}"', f'echo "Saving the current database to $S"',
                          f'{dump_cmd} | gzip > "$S" || {{ echo "!!! The safety dump failed — stopping here."; exit 1; }}']
            if v.get("stop") and sib:
                lines += [f"echo 'Stopping {', '.join(sib)}'", f"{cl} stop {' '.join(q(x) for x in sib)}"]
            lines += [f"echo 'Loading the dump into {c}…'", db_load_bash(cli, c, st["type"], st.get("user") or "", dump)
                      + " || RC=$?"]
            if v.get("stop") and sib:
                lines += [f"echo 'Starting {', '.join(sib)} again'", f"{cl} start {' '.join(q(x) for x in sib)}"]
            if fetch:
                lines.append(f"rm -f {q(dump)}")
            lines.append('exit "${RC:-0}"')
            cmds = ([fetch] if fetch else []) + [["bash", "-c", "\n".join(lines)]]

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
        sdir = os.path.realpath(os.path.expanduser(s.get("dir") or ""))
        if not sdir or not compose:
            self._result("♻ Restore the stack", False, "This stack's folder isn't known, so it can't be restored here.")
            return
        names = [c["name"] for c in s.get("containers") or []]
        binds: list[str] = []
        if names:
            rc, out = _run_quiet(cli + ["inspect"] + names, timeout=30)
            try:
                for info in json.loads(out) if rc == 0 else []:
                    for m in info.get("Mounts") or []:
                        src = m.get("Source") or ""
                        if m.get("Type") == "bind" and os.path.isdir(src) and \
                                not src.startswith(("/var/run", "/run", "/etc", "/sys", "/proc", "/dev")):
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
        written = [os.path.expanduser(x).rstrip("/") for x in job_sources(job)]
        srcs = [(os.path.realpath(w), w) for w in written]

        def as_backed_up(f: str) -> str | None:
            for real, w in srcs:
                if f == real or f.startswith(real.rstrip("/") + "/"):
                    return w + f[len(real):]
            return None
        covered = [as_backed_up(f) for f in folders if as_backed_up(f)]
        missing = [f for f in folders if not as_backed_up(f)]
        names = {c["name"]: c.get("labels", {}).get("com.docker.compose.service", "") for c in s.get("containers") or []}
        dbs = []
        for k, j, st in db_dump_steps(self.state):
            if st["container"] in names:
                folder = os.path.expanduser(st["folder"]).rstrip("/")
                nodes, _e = snap_ls(ctx, snap, folder)
                fs = sorted([n["path"] for n in nodes or [] if n["type"] == "file" and
                             is_dump_of(n["path"], st["container"], safety=False)], reverse=True)
                if fs:
                    dbs.append((st, fs[0], names[st["container"]]))
        self.call_from_thread(self._stack_restore_confirm, s, cli, compose, covered, missing, kind, ctx, snap, dbs)

    def _stack_restore_confirm(self, s, cli, compose, covered, missing, kind, ctx, snap, dbs) -> None:
        when = snap.get("time", "")[:16].replace("T", " ")
        q = shlex.quote
        cmp = " ".join(q(x) for x in compose)
        cl = " ".join(q(x) for x in cli)
        lines = ["set -o pipefail", f"echo 'Stopping {s['name']}'",
                 # still running (a hung container, no permission): restoring under a live database can damage it
                 f"{cmp} down || {{ echo " + q(f"❌ Couldn't stop {s['name']} — nothing was restored.") + "; exit 1; }"]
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
                lines += [f"    echo 'Starting only the database ({svc}) to load its dump'",
                          f"    {cmp} up -d {q(svc)} || RC=$?", "    sleep 15"]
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
                other = [job_title(k3, j3) for k3, j3 in all_jobs(self.state) if k3 in ("restic", "borg", "kopia")
                         for r3 in restic_repos(j3) if os.path.expanduser(r3.get("password_file") or "") == f2
                         and repo_key(r3["repo"]) != repo_key(repo)]
                if other:   # the same file opens another repository too: changing it would lock that one out
                    notes.append(f"⚠️ {job_title(k2, j2)} uses the same repository, but its password file {f2} also "
                                 f"opens another repository ({', '.join(dict.fromkeys(other))}) — not changed. Give "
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
                items.append((f"{'🔒 ' if r.get('append_only') else ''}{j['name']}: {r['repo']}",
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
        bucket = (spec.split(":", 1)[1].strip("/").split("/")[0] if ":" in spec else "") or "YOUR-BUCKET"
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
        text = (f"🔒 {job['name']} → {repo}\n\nAn undeletable copy can only be added to: ransomware, or someone with "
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
            self._result("🔒 Undeletable copy", ok, (f"{repo} is now append-only: backups are added there, never "
                                                     "pruned from here." if not now else
                                                     f"{repo} is pruned normally again.") if ok else msg)
        self.push_screen(ResticSnapshotsModal(f"🔒 Undeletable copy — {job['name']}", text),
                         lambda _r=None: self._menu_fns(f"🔒 {repo}", [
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
            cmd = ["kopia", "diff", a.get("root", a["id"]), b.get("root", b["id"]), "--files"]
            env = {**os.environ, **ctx.get("envd", {})}
        try:
            res = subprocess.run(cmd, capture_output=True, text=True, timeout=3600, env=env)
            out = (res.stdout or "") + (("\n" + res.stderr) if res.returncode and res.stderr else "")
        except (OSError, subprocess.TimeoutExpired) as e:
            out = str(e)
        lines = out.splitlines()
        counts = {"+": 0, "-": 0, "M": 0}
        for ln in lines:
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
            {"kind": "note", "value": f"[bold]{repo}[/bold]\nThe new password is added and tested first; only then is "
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

        def done(ok: bool, msg: str) -> None:
            self.call_from_thread(self._result, "🔑 Change password", ok, msg + ("\n\n" + "\n".join(log) if log else ""))
        fd, tmp = tempfile.mkstemp(prefix="bm-newpw-")
        try:
            with os.fdopen(fd, "w") as fh:
                fh.write(new + "\n")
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
                if drop:
                    rc, out = _run_quiet(restic_ctx_cmd(ctx, "key", "remove", old_id, "--password-file", tmp),
                                         timeout=300)
                    log.append("✅ old password removed" if rc == 0 else f"⚠️ the old password couldn't be removed "
                               f"(both work for now): {out.strip()[-200:]}")
                else:
                    log.append(f"ℹ️ the old password still works too (remove it later: restic key remove {old_id})")
            elif kind == "borg":
                ctx = self._engine_ctx("borg", job, idx)
                env = {**os.environ, **ctx.get("envd", {}), "BORG_NEW_PASSPHRASE": new}
                res = subprocess.run(["borg", "key", "change-passphrase", ctx["repo"]], capture_output=True, text=True,
                                     env=env, timeout=600)
                if res.returncode != 0:
                    return done(False, f"borg couldn't change it — nothing changed:\n{(res.stderr or '')[-400:]}")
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
                log.append("✅ password changed")
            if kind == "backrest":
                stamp = time.strftime('%Y%m%d-%H%M%S')
                # every destination on this repository — also ones merged into another plan (each has its own
                # password file)
                plans = [d2 for j2 in self.state.get("backrest_jobs", []) for d2 in br_dests(j2)
                         if d2.get("uri") == job["uri"]]
                # your own restic jobs on it (the plans' own files are updated just below)
                log += self._also_new_password("restic", job["uri"], new,
                                               {str(BR_SECRET_DIR / d2["name"]) + ".pass" for d2 in plans})
                for j2 in plans:
                    f2 = Path(str(BR_SECRET_DIR / j2["name"]) + ".pass")
                    subprocess.run(["sudo", "-n", "cp", "-p", str(f2), f"{f2}.old-{stamp}"], capture_output=True)
                    ok2, err2 = _sudo_install_bytes((new + "\n").encode(), f2, 0o600)
                    log.append(f"✅ password file updated: {f2}" if ok2 else f"❌ {f2}: {err2}")
                log_activity("Security", f"Password changed for {_no_login(r['repo'])} ({job_title(kind, job)})")
                return done(True, (f"New password for {_no_login(r['repo'])}:\n\n    {new}\n\nSave it NOW (password "
                                   "manager or paper).\n" if show else f"{_no_login(r['repo'])} now uses your new password.\n") +
                            (f"{len(plans)} migrated plan(s) on this repository use it now. " if len(plans) > 1 else "") +
                            ("Backrest itself still has the OLD password — it keeps working, since the old one "
                             "wasn't removed. " if not drop else
                             "If Backrest still runs this repository, change its password there too. ") +
                            "Make a new 🧾 Disaster-Recovery Sheet if you keep a printed one.")
            # the password file: keep the old one (private) and write the new one
            shared = [j2["name"] for k2, j2 in all_jobs(self.state) if k2 in ("restic", "borg", "kopia")
                      for r2 in restic_repos(j2) if os.path.expanduser(r2.get("password_file") or "") == pf
                      and r2["repo"] != r["repo"]]
            target = pf
            if shared:   # another repository uses the same file with the old password: give this one its own file
                target = str(Path(pf).with_name(f"{job['name']}-{idx}.pass"))
                if idx == 1:
                    job["password_file"] = target
                else:
                    job["extra_repos"][idx - 2]["password_file"] = target
                save_state(self.state)
                self._regenerate_job(kind, job)
            if os.path.exists(target):
                keep = f"{target}.old-{time.strftime('%Y%m%d-%H%M%S')}"
                shutil.copy2(target, keep)
                os.chmod(keep, 0o600)
            fd2 = os.open(target, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
            with os.fdopen(fd2, "w") as fh:
                fh.write(new + "\n")
            log.append(f"✅ password file updated: {target}" + (f" (its own now — {', '.join(shared)} keep(s) {pf})"
                                                                if shared else ""))
            log += self._also_new_password(kind, r["repo"], new, {pf, target})
            log_activity("Security", f"Password changed for {_no_login(r['repo'])} ({job_title(kind, job)})")
            done(True, (f"New password for {r['repo']}:\n\n    {new}\n\nSave it NOW (password manager or paper) — "
                        "the old one no longer opens this repository.\n" if show else
                        f"{r['repo']} now uses your new password.\n") +
                 "Make a new 🧾 Disaster-Recovery Sheet if you keep a printed one.")
        except Exception as e:  # noqa: BLE001
            done(False, f"Stopped: {e}")
        finally:
            try:
                os.unlink(tmp)
            except OSError:
                pass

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
            ("🚀 Set up my first backup (3 questions)", self._firstrun_guide),
            ("Not now — I'll look around (it's on the Home page any time)", lambda: None)])

    def _firstrun_guide(self) -> None:
        self._firstrun_dests()

    @work(thread=True, exclusive=True, group="firstrun")
    def _firstrun_dests(self) -> None:
        host = socket.gethostname().split(".")[0] or "this-computer"
        dests: list[tuple[str, str]] = []
        devs, _e = list_block_devices()
        seen_mp: set[str] = set()
        for d in devs:
            for mp in d.get("mounts") or []:
                if mp in seen_mp or not mp.startswith(("/media/", "/run/media/", "/mnt/")) and not \
                        (d.get("removable") and mp not in ("/", "/boot", "/home", "[SWAP]")):
                    continue
                seen_mp.add(mp)
                dests.append((f"💾 Drive at {mp} ({human_size(int(d.get('size') or 0))})",
                              f"{mp.rstrip('/')}/backups/{host}-restic"))
        remotes = sorted(get_rclone_remotes_detailed(), key=lambda r: r["type"] != "crypt")
        for r in remotes:
            rn = r["name"].rstrip(":")          # (rclone lists remotes as "name:" — one colon, not two)
            dests.append((f"☁️ {rn} ({r['type']}{' — encrypted' if r['type'] == 'crypt' else ''})",
                          f"rclone:{rn}:backups/{host}-restic"))
        dests.append(("📁 A folder I'll type", "__custom"))
        if not any(v.startswith("rclone:") for _l, v in dests):
            dests.insert(-1, ("☁️ A cloud account — set one up first (opens ☁️ Remotes)", "__newremote"))
        home = str(Path.home())
        sub = f"{host}-restic"

        def browse_where(modal, inp) -> None:
            """📂 Browse follows step 2: a cloud account → its folders; a drive → that drive; 'a folder I'll type'
            → this computer. The backup gets its own '<host>-restic' folder inside the one picked."""
            where = modal.collect().get("where", "")
            if where.startswith("rclone:"):
                remote = where[len("rclone:"):].split(":", 1)[0] + ":"

                def chosen(path) -> None:
                    if path is not None:
                        inp.value = "rclone:" + source_location(remote, "/".join(p for p in (path.strip("/"), sub) if p))
                typed = inp.value.strip()
                at = typed[len("rclone:" + remote):].strip("/") if typed.startswith("rclone:" + remote) else ""
                at = at.rsplit("/", 1)[0] if at.endswith(sub) else at
                self.push_screen(FolderBrowserModal(remote, remote.rstrip(":"), at,
                                                    title=f"☁️ Choose a folder on {remote.rstrip(':')} — a '{sub}' "
                                                          "folder is made inside it", show_files=True), chosen)
                return
            if where == "__newremote":
                self.notify("Set up the cloud account first (Create it takes you there) — then browse it.", timeout=6)
                return
            typed = os.path.expanduser(inp.value.strip())
            start = os.path.dirname(typed.rstrip("/")) if typed.startswith("/") and os.path.isdir(
                os.path.dirname(typed.rstrip("/"))) else where.rsplit("/backups/", 1)[0] if where.startswith("/") else \
                next((d for d in (f"/media/{getpass_user()}", "/mnt", "/media") if os.path.isdir(d)), home)

            def chosen_local(path) -> None:
                if path:
                    inp.value = os.path.join(path, sub)
            self.push_screen(FolderBrowserModal(LOCAL_SOURCE, "This computer", start,
                                                title=f"📂 Choose a folder — a '{sub}' folder is made inside it",
                                                show_files=True), chosen_local)

        fields = [
            {"kind": "note", "value": "Three questions and you have a working, scheduled, encrypted backup (restic). "
                                      "Everything it makes is a plain script + systemd timer you can read and run "
                                      "without this program."},
            {"kind": "select", "id": "what", "label": "1. What should be backed up?", "value": "home",
             "options": [(f"🏠 My whole home folder ({home}) — caches skipped", "home"),
                         ("📄 Documents, Pictures, Desktop, Music, Videos", "docs"),
                         ("📁 A folder I'll type", "custom")]},
            {"kind": "input", "browse": "folder", "id": "what_path",
             "label": "   …or a folder (📂 Browse or type — this is what's backed up when filled in):", "value": ""},
            {"kind": "select", "id": "where", "label": "2. Where should the backup go?", "value": dests[0][1],
             "options": dests},
            {"kind": "input", "browse": browse_where, "id": "where_path",
             "label": "   …exactly where on it (optional — 📂 Browse opens the place picked above):", "value": ""},
            {"kind": "select", "id": "when", "label": "3. How often?", "value": "*-*-* 02:00:00",
             "options": [("Every night at 2:00", "*-*-* 02:00:00"), ("Every 6 hours", "*-*-* 00/6:00:00"),
                         ("Every hour", "hourly"), ("Once a week (Sunday 3:00)", "Sun *-*-* 03:00:00")]},
        ]

        def validate(v: dict) -> str | None:
            if v["what_path"].strip():
                v["what"] = "custom"                  # (a folder filled in is what's backed up)
            if v["what"] == "custom" and not Path(os.path.expanduser(v["what_path"].strip() or "/nonexistent")).is_dir():
                return "That folder to back up doesn't exist."
            if v["where_path"].strip() or v["where"] == "__custom":
                w = os.path.expanduser(v["where_path"].strip())
                if w.startswith("rclone:"):
                    return None
                if not w.startswith("/"):
                    return "Type a full path for the backup folder (e.g. /mnt/backup/mine), or 📂 Browse."
                src = os.path.expanduser(v["what_path"].strip()) if v["what"] == "custom" else home
                if w == src or w.startswith(src.rstrip("/") + "/"):
                    return "The backup can't go inside the folder it backs up — pick another disk or folder."
            return None

        def go(v: dict | None) -> None:
            if not v:
                return
            if v["what_path"].strip():
                v["what"] = "custom"
            if v["where"] == "__newremote" and not v["where_path"].strip():
                self._switch_to_view("view-remotes")
                self._result("🚀 First backup", True, "Add your cloud account here (⚙️ Remote Setup) — choose "
                             "'encrypt it' when asked. Then press 🚀 Set Up My First Backup on the Home page again.")
                return
            self._firstrun_create(v, home, host)
        self.call_from_thread(self.push_screen, FormModal("🚀 Your first backup", fields, "Create it", "success",
                                                          validate), go)

    def _firstrun_create(self, v: dict, home: str, host: str) -> None:
        if v["what"] == "home":
            sources = [home]
        elif v["what"] == "docs":
            sources = [str(Path(home) / d) for d in ("Documents", "Pictures", "Desktop", "Music", "Videos")
                       if (Path(home) / d).is_dir()] or [home]
        else:
            sources = [os.path.expanduser(v["what_path"].strip()).rstrip("/") or "/"]
        repo = os.path.expanduser(v["where_path"].strip()) if v["where_path"].strip() or v["where"] == "__custom" \
            else v["where"]
        names = taken_job_names(self.state)
        name = "my-files"
        n = 2
        while name in names:
            name, n = f"my-files-{n}", n + 1
        excl = "*.tmp,*.part,*~"
        if v["what"] == "home":
            excl += ",.cache,.local/share/Trash,node_modules,.var/app/*/cache,Downloads/*.iso"
        if repo.startswith("/"):
            try:
                Path(repo).mkdir(parents=True, exist_ok=True)
            except OSError as e:
                self._result("🚀 First backup", False, f"Couldn't make {repo}: {e.strerror or e}")
                return
        self._commit_restic_entry({"name": name, "source": sources[0], "sources": sources, "repo": repo,
                                   "schedule": v["when"], "keep_daily": 7, "keep_weekly": 4, "keep_monthly": 12,
                                   "excludes": excl, "custom_pass_file": "", "raw_pass": "",
                                   "create_marker": True, "import_existing": False})   # (you just picked the folder)
        job = next((j for j in self.state.get("restic_jobs", []) if j["name"] == name), None)
        if not job:
            self._result("🚀 First backup", False, "The job couldn't be created — see the status line.")
            return
        log_activity("Setup", f"First-run guide created {name}: {', '.join(sources)} → {repo}")
        pw = job["password_file"]
        self._switch_to_view("view-restic")
        self.notify(f"⚠️ Your backup password is in {pw}. Without it the backup can't be opened — copy it "
                    "somewhere safe (password manager or the 🧾 DR sheet).", severity="warning", timeout=20)
        cfg = notify_cfg(self.state)
        told = bool(discord_channels(self.state) or cfg.get("desktop") or cfg.get("ntfy_url") or
                    cfg.get("gotify_url") or cfg.get("email_to"))

        def desktop_on() -> None:
            self.state.setdefault("notify", {})["desktop"] = True
            save_state(self.state)
            self.notify("🖥 Desktop notifications are on — a failed backup tells you (more choices: 🔔 Alerts).",
                        timeout=8)
            self._firstrun_next(job, name)
        if not told:      # (a backup that fails without anyone knowing is the commonest way to lose data)
            self._menu_fns(f"✅ '{name}' is set up. 🔔 Who should hear about it when a backup fails?", [
                ("🖥 A notification on this computer's desktop (recommended — nothing to set up)", desktop_on),
                ("📱 My phone or email (ntfy, email, Discord…) — opens 🔔 Alerts", lambda: (
                    self._switch_to_view("view-notify"), self._firstrun_next(job, name))),
                ("Nobody for now", lambda: self._firstrun_next(job, name))])
            return
        self._firstrun_next(job, name)

    def _firstrun_next(self, job: dict, name: str) -> None:
        self._menu_fns(f"✅ '{name}' is set up", [
            ("▶ Run the first backup now (then it runs on its schedule)",
             lambda: self.run_restic_action_worker(job, mode="backup")),
            ("🛟 Show my Recovery Scorecard (what else to protect)", lambda: self._switch_to_view("view-recovery")),
            ("🧾 Print the Disaster-Recovery Sheet (the password!)", self._firstrun_dr_sheet),
            ("Later", lambda: None)])

    def _firstrun_dr_sheet(self) -> None:
        self._switch_to_view("view-recovery")
        fn = getattr(self, "_recovery_sheet_make", None)
        if fn:
            fn()


    # ----- 🔐 backup security check -----
    def _sec_refresh(self) -> None:
        try:
            self.query_one("#sec-summary", Label).update("⏳ Checking every backup…")
        except Exception:
            return
        self._sec_worker()

    @work(thread=True, exclusive=True, group="seccheck")
    def _sec_worker(self) -> None:
        rows = sec_checks(self.state)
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
            t.add_row(*(("○", "", "No backups yet — 🚀 Set Up My First Backup (Home page) — then this checks it.", "")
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

