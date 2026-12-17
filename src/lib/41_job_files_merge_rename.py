# --- MAIN TUI APP ---
# --- 📄 What each job made · ✋ hand-edit protection · 🩺 setup doctor ---
GENERATED_DB = CONFIG_DIR / "generated.json"     # sha256 of every script / unit as backupmanager last wrote it
HAND_EDIT_EVENTS: list[dict] = []                # for the app to tell you about (and offer to undo)


def all_jobs(state: dict) -> list[tuple[str, dict]]:
    return ([("restic", j) for j in state.get("restic_jobs", [])] +
            [(j.get("engine", "borg"), j) for j in state.get("backup_jobs", [])] +
            [("backrest", j) for j in state.get("backrest_jobs", [])] +
            [("sync", j) for j in state.get("syncs", [])] +
            [("mount", m) for m in state.get("mounts", [])] +
            [("snapshot", j) for j in state.get("snapshot_jobs", [])] +
            [("cfgbak", j) for j in state.get("cfgbak_jobs", [])])


def current_job(state: dict, kind: str, job: dict) -> dict | None:
    """The job a window, a menu or an old list of findings means, as it is in the settings NOW (every edit puts a new object there, and it
    may be removed). None: not there any more. What isn't a job of a list is given back as it is."""
    key = "id" if kind == "sync" else "name"
    if kind not in ("restic", "borg", "kopia", "tar", "backrest", "sync", "mount", "snapshot", "cfgbak") or not isinstance(job, dict) or \
            not job.get(key):
        return job
    mine = [j for k, j in all_jobs(state) if k == kind and j.get(key) == job.get(key) and (kind != "snapshot" or j.get("fs") == job.get("fs"))]
    return next((j for j in mine if j is job), mine[0] if mine else None)


def taken_job_names(state: dict, but: dict | None = None) -> set[str]:
    """Every name a job already uses — a new or renamed job must pick another. (Sync jobs are known by 'id',
    Backrest plans by 'plan_id' and 'name', the rest by 'name'.) but: leave this job out (a rename: its own names
    and tags are fine — only the others' count)."""
    jobs = [j for _k, j in all_jobs(state)] + state.get("pbs_jobs", []) + state.get("replications", [])
    jobs = [j for j in jobs if j is not but]
    return {n for j in jobs for n in (j.get("plan_id"), j.get("name"), j.get("id")) if n} | \
        {t for j in jobs for t in job_tags(j)}


def job_tags(job: dict) -> set[str]:
    """The tags / archive prefixes a job's backups are filed under that aren't simply its name (kept after a
    rename, or a merged-in destination's own) — another job with that name would mix its backups and retention
    with these."""
    tags = {job.get("tag")} | {r.get("tag") for r in job.get("extra_repos") or []}
    return {t for t in tags if t and t != job.get("name")}


def name_taken_note(state: dict, name: str) -> str:
    """Why a name can't be used, in plain words ("" when it's free)."""
    for _k, j in all_jobs(state):
        if name in job_tags(j):
            return (f"'{name}' is still the tag of the backups of job '{j.get('plan_id') or j.get('name')}' "
                    "(renamed or merged from it) — a new job with that name would mix its backups and clean-up "
                    "with those. Pick another name.")
    return f"There's already a job called '{name}' — pick another name." if name in taken_job_names(state) else ""


def job_title(kind: str, job: dict) -> str:
    name = job.get("plan_id") or job.get("label") or job.get("name") or job.get("id") or "?"
    return {"restic": "Restic job", "borg": "Borg job", "kopia": "Kopia job", "tar": "tar job",
            "backrest": "Backrest plan", "sync": "Sync job", "mount": "Mount", "snapshot": "Snapshot schedule",
            "cfgbak": "Config backup schedule"}.get(kind, kind) + f" '{name}'"


def job_artifacts(state: dict, kind: str, job: dict) -> dict:
    """Every plain file a job is made of, the cron lines it uses, and how to run it without backupmanager."""
    files: list[dict] = []

    def f(path, what, root=False, unit="", scope="", secret=False, main=True):
        files.append({"path": str(path), "what": what, "root": root, "unit": unit, "scope": scope,
                      "secret": secret, "main": main and not secret})
    run, cron, logs = [], [], ""
    cron_unread = False
    sysd = Path("/etc/systemd/system")
    if kind in ("restic", "borg", "kopia", "tar"):
        name = job["name"]
        base = f"restic-backup-{name}" if kind == "restic" else backup_unit_base(kind, name)
        script = SCRIPTS_DIR / f"{base}.sh" if kind == "restic" else backup_script_path(kind, name)
        f(script, "the backup script (does everything: backup, retention, notifications)")
        f(SYSTEMD_USER_DIR / f"{base}.service", "systemd user service (runs the script)", unit=f"{base}.service",
          scope="user")
        f(SYSTEMD_USER_DIR / f"{base}.timer", "systemd user timer (the schedule)", unit=f"{base}.timer", scope="user")
        if kind == "tar":
            # (one passphrase for the whole job — and none at all when it isn't encrypted)
            if job.get("encrypt") or job.get("password_file"):
                f(job.get("password_file") or RESTIC_SECRETS_DIR / f"{name}.pass", "password of its encrypted archives", secret=True)
        else:
            for r in restic_repos(job):
                f(r.get("password_file") or RESTIC_SECRETS_DIR / f"{name}.pass",
                  f"repository password for {r['repo']}", secret=True)
        run = [f"systemctl --user start {base}.service      # run it now, like the timer does",
               f"bash {shlex.quote(str(script))}               # or run the script directly",
               f"systemctl --user list-timers {base}.timer     # when it runs next"]
        logs = f"journalctl --user -u {base}.service   ·   {RESTIC_LOGS_DIR if kind == 'restic' else SCRIPTS_DIR / 'logs'}"
    elif kind == "backrest":
        base = br_unit_base(job)
        f(ROOT_LIB_DIR / f"{base}.sh", "the backup script (runs as root)", root=True)
        f(sysd / f"{base}.service", "systemd system service", root=True, unit=f"{base}.service", scope="system")
        f(sysd / f"{base}.timer", "systemd system timer (the schedule)", root=True, unit=f"{base}.timer",
          scope="system")
        f(BR_SECRET_DIR / f"{job['name']}.pass", "repository password (root only)", root=True, secret=True)
        run = [f"sudo systemctl start {base}.service", f"sudo bash {ROOT_LIB_DIR / (base + '.sh')}"]
        logs = f"sudo journalctl -u {base}.service"
    elif kind == "sync":
        script = sync_script_path(state, job)
        trig = job.get("trigger", "manual")
        f(script, "the sync script", root=trig == "cron-root")
        if trig == "realtime" and not job.get("paused"):
            u = sync_unit_name(job)
            f(SYSTEMD_USER_DIR / u, "systemd user service (watches for changes)", unit=u, scope="user")
        if sync_scheduler(job) == "timer" and not job.get("paused"):
            sp, tp = sync_timer_paths(job)
            rt = trig == "cron-root"
            sc = "system" if rt else "user"
            f(sp, f"systemd {'system' if rt else 'user'} service (runs the script once)", root=rt, unit=sp.name, scope=sc)
            f(tp, f"systemd {'system' if rt else 'user'} timer (the schedule; catches up after a power cut)", root=rt,
              unit=tp.name, scope=sc)
        if sync_on_cron(job):
            lines, cron_unread = sync_cron_lines(job)
            cron += [("root: " if trig == "cron-root" else "") + l for l in lines]
        run = [("sudo " if trig == "cron-root" else "") + f"bash {shlex.quote(str(script))}"]
        logs = str(sync_run_dirs(job)["log"]) + (f"   ·   journalctl --user -u {sync_unit_name(job)}"
                                                  if job.get("trigger") == "realtime" else "")
        if sync_scheduler(job) == "timer":
            tn = sync_timer_paths(job)[1].name
            sc = "sudo systemctl" if trig == "cron-root" else "systemctl --user"
            run += [f"{sc} start {sync_timer_base(job)}.service      # run it now, like the timer does",
                    f"{sc} list-timers {tn}     # when it runs next"]
    elif kind == "mount":
        svc = job.get("unit_name") or f"rclone-mount-{job['name']}.service"
        system = job.get("scope") == "system"
        path = (system_mount_unit(job) or str(sysd / os.path.basename(svc))) if system else job.get("unit_path") or str(SYSTEMD_USER_DIR / svc)
        f(path, "systemd service that keeps the mount up", root=system, unit=svc, scope="system" if system else "user")
        sc = "sudo systemctl" if system else "systemctl --user"
        run = [f"{sc} start {svc}", f"{sc} status {svc}"]
        logs = f"{'sudo journalctl' if system else 'journalctl --user'} -u {svc}"
    elif kind == "snapshot":
        base = snapshot_unit_base(job)
        f(_snapshot_lib_dir(base) / f"{base}.sh", "the snapshot script (runs as root)", root=True)
        f(sysd / f"{base}.service", "systemd system service", root=True, unit=f"{base}.service", scope="system")
        f(sysd / f"{base}.timer", "systemd system timer (the schedule)", root=True, unit=f"{base}.timer",
          scope="system")
        run = [f"sudo systemctl start {base}.service"]
        logs = f"sudo journalctl -u {base}.service"
    elif kind == "cfgbak":
        base = cfgbak_unit_base(job)
        f(SYSTEMD_USER_DIR / f"{base}.service", "systemd user service", unit=f"{base}.service", scope="user")
        f(SYSTEMD_USER_DIR / f"{base}.timer", "systemd user timer (the schedule)", unit=f"{base}.timer", scope="user")
        f(CFGBAK_JOB_BIN, "the program it runs (a copy of backupmanager kept for scheduled config backups)",
          main=False)
        run = [f"systemctl --user start {base}.service"]
        logs = f"journalctl --user -u {base}.service"
    if kind in ("restic", "borg", "kopia", "tar", "backrest", "sync"):
        hook = pre_hook_path(kind, job)
        f(hook, "pre-backup steps (database dumps, pausing containers, commands)", root=_root_hook(kind, job), main=False)
        for b, what in ((check_unit_base(kind, job), "repository check"), (drill_unit_base(kind, job), "restore drill")):
            for d, root in ((SYSTEMD_USER_DIR, False), (sysd, True)):
                for ext in ("service", "timer"):
                    if (d / f"{b}.{ext}").exists():
                        f(d / f"{b}.{ext}", f"{what} {ext}", root=root, unit=f"{b}.{ext}",
                          scope="system" if root else "user", main=False)
    sudo_ok: list[bool] = []
    for x in files:
        x["exists"] = _file_there(x["path"], x["root"], sudo_ok)
    return {"files": files, "cron": cron, "cron_unread": cron_unread, "run": run, "logs": logs}


def sync_cron_lines(job: dict) -> tuple[list[str], bool]:
    """(a sync's own lines in the one crontab it runs from, couldn't that crontab be read?). Only its exact mark counts: 'photos'
    never takes the line of 'photos-2', or one of yours that has that word in it."""
    try:
        ok, text = crontab_read(job.get("trigger") == "cron-root")
    except (OSError, ValueError):      # (a crontab that isn't UTF-8)
        return [], True
    if not ok:
        return [], shutil.which("crontab") is not None      # (no crontab program at all: then it really doesn't run)
    mark, lines, out = CRON_MARK + str(job.get("id")), text.splitlines(), []
    for i, l in enumerate(lines):
        s = l.strip()
        if s and s != mark and (s.endswith(mark) or (i and lines[i - 1].strip() == mark)):
            out.append(l)
    return out, False


def _file_there(path: str, root: bool, sudo_ok: list[bool]) -> bool | None:
    """Is the file there? True / False — or None when only root may look (a root-only folder) and sudo would need
    your password right now: not knowing isn't "missing" (Backrest plans keep their passwords in such a folder)."""
    if os.path.exists(path):
        return True
    if not root:
        return False
    parent = os.path.dirname(path) or "/"
    try:
        return os.path.basename(path) in os.listdir(parent)   # we may list its folder (even if not enter it)
    except FileNotFoundError:
        pass                                 # (the folder itself is gone: root's answer is the same, but ask)
    except OSError:
        pass
    if not sudo_ok:
        sudo_ok.append(_run_quiet(["sudo", "-n", "true"], timeout=5)[0] == 0)
    if not sudo_ok[0]:
        return None
    return _run_quiet(["sudo", "-n", "test", "-e", path], timeout=5)[0] == 0


def artifacts_text(state: dict, kind: str, job: dict) -> str:
    a = job_artifacts(state, kind, job)
    db = _gen_db().get("hashes", {})
    lines = [f"{job_title(kind, job)} is made of these plain files — they keep working without backupmanager:", ""]
    for x in a["files"]:
        if not x["exists"] and "pre-backup" in x["what"]:
            continue
        mark = ("🔒 root only, not checked  " if x["exists"] is None else "❌ missing  " if not x["exists"] else
                ("✋ edited   " if _hand_edited(x["path"], db) else ""))
        lines.append(f"  {mark}{x['path']}" + ("   (root)" if x["root"] else ""))
        lines.append(f"      {x['what']}" + ("  — keep it private (chmod 600)" if x["secret"] else ""))
    if job.get("crumbs"):
        lines += ["", f"Breadcrumbs ({CRUMB_NAME} — they identify each place so a missing or moved one is caught):"]
        for c in job["crumbs"]:
            here = crumb_read(c["path"])
            lines.append(f"  {'✅' if here and here.get('id') == c['id'] else '❓'} {c['role']}: {c['path']}")
    if a["cron_unread"]:
        lines += ["", "Cron line: not checked — that crontab couldn't be read just now."]
    if a["cron"]:
        lines += ["", "Crontab lines:"] + [f"  {c}" for c in a["cron"]]
    if a["run"]:
        lines += ["", "Run it by hand:"] + [f"  {r}" for r in a["run"]]
    if a["logs"]:
        lines += ["", f"Logs: {a['logs']}"]
    lines += ["", "Edit any of these by hand if you like — backupmanager notices, keeps a copy of your version "
              "before it rewrites the file, and asks whether to put yours back."]
    return "\n".join(lines)


def _gen_db() -> dict:
    try:
        db = json.loads(GENERATED_DB.read_text())
    except (OSError, ValueError):
        db = None
    db = db if isinstance(db, dict) else {}      # (a damaged one stopped every start)
    for k in ("hashes", "pinned"):
        if not isinstance(db.get(k), dict):
            db[k] = {}
    return db


def _gen_save(db: dict) -> None:
    try:
        tmp = GENERATED_DB.with_suffix(".tmp")
        tmp.write_text(json.dumps(db, indent=1))
        os.replace(tmp, GENERATED_DB)
    except OSError:
        pass


def _file_sha(path: str) -> str:
    try:
        return hashlib.sha256(Path(path).read_bytes()).hexdigest()
    except OSError:
        return ""


def _hand_edited(path: str, db_hashes: dict) -> bool:
    h = db_hashes.get(path)
    cur = _file_sha(path)
    return bool(h and cur and cur != h)


def _guarded_paths(state: dict, kind: str, job: dict) -> list[str]:
    """Scripts and units only (never password files); root-owned ones count when they're readable."""
    try:
        return [x["path"] for x in job_artifacts(state, kind, job)["files"]
                if x["main"] and os.access(x["path"], os.R_OK)]
    except Exception:  # noqa: BLE001
        return []


def gen_record(paths: list[str]) -> None:
    db = _gen_db()
    for p in paths:
        h = _file_sha(p)
        if h:
            db.setdefault("hashes", {})[p] = h
    _gen_save(db)


def gen_rehash(path, old_text: str) -> None:
    """A small in-place upgrade of a generated file: if it was untouched before, it still counts as ours."""
    p = str(path)
    db = _gen_db()
    if db.get("hashes", {}).get(p) == hashlib.sha256(old_text.encode()).hexdigest():
        db["hashes"][p] = _file_sha(p)
        _gen_save(db)


def gen_seed(state: dict) -> None:
    """First run: remember every generated file as it is now."""
    db = _gen_db()
    hs = db.setdefault("hashes", {})
    for kind, job in all_jobs(state):
        for p in _guarded_paths(state, kind, job):
            if p not in hs:
                h = _file_sha(p)
                if h:
                    hs[p] = h
    _gen_save(db)


def _save_hand_edit(p: str, data: bytes, stamp: str) -> tuple[str, bool]:
    """Your edited version of a file, kept beside it: (the copy's path, is it root's folder?)."""
    copy = f"{p}.hand-edited-{stamp}"
    root = not os.access(os.path.dirname(p), os.W_OK)
    if root:
        _sudo_install_bytes(data, Path(copy), 0o644)
    else:
        with open(os.open(copy, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600), "wb") as fh:
            fh.write(data)
        with contextlib.suppress(OSError):      # (readable for whoever could read the file itself, no one else: it may hold a login)
            os.chmod(copy, os.stat(p).st_mode & 0o666)
    return copy, root


def keep_hand_edits(paths, title: str, why: str) -> list[str]:
    """Call BEFORE a job's scripts / units go for good (a rename, another place or trigger): each keeps a version in 🗂 Changed
    Files, and one you edited by hand also a copy beside it. Returns what to tell; OSError when such a copy can't be made."""
    paths = [str(p) for p in paths if os.path.exists(p)]
    fh_keep_many(paths, why)
    db, notes = _gen_db(), []
    for p in paths:
        if not _hand_edited(p, db["hashes"]):
            continue
        copy, _root = _save_hand_edit(p, Path(p).read_bytes(), time.strftime("%Y%m%d-%H%M%S"))
        if not path_exists(Path(copy), True):
            raise OSError(errno.EACCES, f"your edited {os.path.basename(p)} couldn't be copied (needs sudo)")
        notes.append(f"✋ you had edited {os.path.basename(p)}: your version is kept as {copy}, and the job runs a newly written one. "
                     "Copy your change over if you still need it" + (" (\"always keep mine\" was for the old file: set it again after that)"
                                                                     if db["pinned"].get(p) else ""))
        log_activity("Hand edit", f"Saved a copy of your edited {os.path.basename(p)} ({title})", copy, [{"type": "file", "path": copy}])
    return notes


def gen_forget(paths) -> None:
    """These files are gone: what was noted of them (as written, "always keep mine") goes too."""
    db = _gen_db()
    for p in map(str, paths):
        if not os.path.exists(p):
            db["hashes"].pop(p, None)
            db["pinned"].pop(p, None)
    _gen_save(db)


def _guard(kind_of, fn):
    """Wrap a generator: files you edited by hand since backupmanager wrote them are kept as a copy (or, if you
    said to keep yours, put straight back), and you're told."""
    def wrapper(*a, **kw):
        try:
            kind, job, state = kind_of(*a, **kw)
            paths = _guarded_paths(state, kind, job)
            db = _gen_db()
            edited = {p: Path(p).read_bytes() for p in paths if _hand_edited(p, db["hashes"])}
            fh_keep_many(paths, f"before saving {job_title(kind, job)}")
        except Exception:  # noqa: BLE001
            return fn(*a, **kw)
        res = fn(*a, **kw)
        try:
            paths = _guarded_paths(state, kind, job) or paths
            gen_record(paths)
            stamp = time.strftime("%Y%m%d-%H%M%S")
            db = _gen_db()
            for p, data in edited.items():
                new = _file_sha(p)
                if new == hashlib.sha256(data).hexdigest():
                    continue    # nothing changed in it after all
                copy, root = _save_hand_edit(p, data, stamp)
                pinned = db.get("pinned", {}).get(p)
                if pinned:     # "always keep my version": put it straight back
                    mode = os.stat(p).st_mode & 0o777
                    if root:
                        _sudo_install_bytes(data, Path(p), mode)
                    else:
                        tmp = Path(p + ".tmp")
                        tmp.write_bytes(data)
                        tmp.chmod(mode)
                        os.replace(tmp, p)
                HAND_EDIT_EVENTS.append({"path": p, "copy": copy, "job": job_title(kind, job), "pinned": bool(pinned),
                                         "root": root})
                log_activity("Hand edit", f"{'Kept' if pinned else 'Saved a copy of'} your edited "
                             f"{os.path.basename(p)} ({job_title(kind, job)})", copy, [{"type": "file", "path": copy}])
        except Exception:  # noqa: BLE001
            debug_swallowed("hand-edit copy")
        return res
    wrapper.__wrapped__ = fn  # type: ignore[attr-defined]
    return wrapper


# --- 🔀 Merge jobs that back up the same folders to different places ---
def _norm_sources(job: dict) -> tuple[str, ...]:
    return tuple(sorted({os.path.realpath(os.path.expanduser(s)).rstrip("/") or "/" for s in job_sources(job)}))


def _excl(job: dict) -> list[str]:
    return excl_list(job.get("excludes") or "")


def _step_key(st: dict) -> tuple:
    """What makes two pre-backup steps the same step: every setting (a VM step for 'web' and one for 'db', or two
    SQLite files, are different steps) — only labels and notes don't count."""
    return tuple(sorted((k, json.dumps(v, sort_keys=True)) for k, v in st.items()
                        if k not in ("label", "note", "notes", "id") and v not in (None, "", [], {})))


def _dump_key(st: dict) -> tuple:
    """The same database dump (whatever folder it's written to)."""
    return (st.get("type"), st.get("container") or "", st.get("command") or "", st.get("db") or "",
            tuple(st.get("containers") or []))


def _norm_loc(x: str) -> str:
    x = (x or "").strip()
    if x.startswith(("/", "~")):
        return os.path.realpath(os.path.expanduser(x)).rstrip("/") or "/"
    return x.rstrip("/")


def merge_candidates(state: dict) -> list[dict]:
    """Pairs of jobs (same tool) backing up exactly the same folders to different places: restic, borg, tar."""
    out = []
    groups = [("restic", state.get("restic_jobs", []))] + \
        [(e, [j for j in state.get("backup_jobs", []) if j.get("engine") == e]) for e in ("borg", "tar")]
    for kind, jobs in groups:
        for i, a in enumerate(jobs):
            for b in jobs[i + 1:]:
                if _norm_sources(a) != _norm_sources(b):
                    continue
                if {repo_key(r["repo"]) for r in restic_repos(a)} & {repo_key(r["repo"]) for r in restic_repos(b)}:
                    continue    # same place: the Exclude Advisor flags that
                if kind == "tar" and (bool(a.get("encrypt")) != bool(b.get("encrypt")) or (
                        a.get("encrypt") and a.get("password_file") != b.get("password_file"))):
                    continue    # one passphrase per tar job: an encrypted destination must stay with its own
                dumps_a = {_dump_key(x) for x in a.get("pre_steps") or [] if x.get("type") in ("postgres", "mysql")}
                dumps_b = {_dump_key(x) for x in b.get("pre_steps") or [] if x.get("type") in ("postgres", "mysql")}
                out.append({"kind": kind, "a": a, "b": b,
                            "same_schedule": (a.get("schedule") or "daily") == (b.get("schedule") or "daily"),
                            "same_excludes": sorted(_excl(a)) == sorted(_excl(b)),
                            "double_dumps": len(dumps_a & dumps_b)})
    brj = state.get("backrest_jobs", [])
    for i, a in enumerate(brj):     # migrated Backrest plans: same folders, read the same way, other repositories
        for b in brj[i + 1:]:
            if sorted(br_live_paths(a)) != sorted(br_live_paths(b)):   # the same real folders — each destination
                continue                                                # keeps its own container paths / mappings
            if {repo_key(d["uri"]) for d in br_dests(a)} & {repo_key(d["uri"]) for d in br_dests(b)}:
                continue
            out.append({"kind": "backrest", "a": a, "b": b,
                        "same_schedule": (a.get("schedule") or "") == (b.get("schedule") or ""),
                        "same_excludes": True, "double_dumps": 0})
    return out


def note_hash(text: str) -> str:
    """The scripts' own key for a destination or folder in a note's name: the start of its md5."""
    return hashlib.md5(text.encode("utf-8", "surrogateescape"), usedforsecurity=False).hexdigest()[:12]


def held_hand_over(kind: str, a: dict, b: dict, repos: list[str] | None = None) -> list[tuple[Path, bytes | None]]:
    """What job a's script noted about its destinations goes along to job b: which backups are kept because files were suddenly gone,
    and which folders were away and aren't compared yet. All of it (a merge: copied, a's own stays for when it's brought back), or only
    these repositories' (a split: moved). Without it the next clean-up removes a backup that was promised to stay, or restic's is never
    let go. Returns what the files were (hand_over_undo). OSError: nothing was handed over."""
    logs = RESTIC_LOGS_DIR if kind == "restic" else backup_logs_dir(kind)
    undo: list[tuple[Path, bytes | None]] = []

    def lines(f: Path) -> list[str]:
        try:
            return [x for x in f.read_text(errors="surrogateescape").splitlines() if x]
        except FileNotFoundError:
            return []

    def write(f: Path, have: list[str]) -> None:
        undo.append((f, f.read_bytes() if f.exists() else None))
        if not have:
            f.unlink(missing_ok=True)
            return
        tmp = f.with_name(f.name + ".new")
        try:
            tmp.write_text("".join(x + "\n" for x in have), errors="surrogateescape")
            os.replace(tmp, f)
        except OSError:
            with contextlib.suppress(OSError):
                tmp.unlink(missing_ok=True)
            raise

    def note(j: dict, what: str) -> Path:
        return logs / f".{j['name']}.{what}"

    # (b may write the same folder another way: its script looks for its own spelling)
    spelled = {_norm_loc(s): s for s in job_sources(b)}

    def as_b(line: str) -> str:
        f = line.split("\t", 2)
        return "\t".join([*f[:2], spelled.get(_norm_loc(f[2]), f[2])]) if len(f) == 3 else line
    want = {note_hash(r) for r in (repos if repos is not None else [x["repo"] for x in restic_repos(a)])}
    try:
        mine = [x for x in lines(note(a, "held")) if repos is None or x in want]
        if mine:
            write(note(b, "held"), list(dict.fromkeys(lines(note(b, "held")) + mine)))
            if repos is not None:
                write(note(a, "held"), [x for x in lines(note(a, "held")) if x not in want])
        for what in JOB_NOTES_BY_DEST:
            for h in sorted(want):
                src, dst = note(a, f"{what}.{h}"), note(b, f"{what}.{h}")
                got = lines(src)
                if not got:
                    continue
                got = [as_b(x) for x in got] if what == "hold-since" else got
                write(dst, list(dict.fromkeys(lines(dst) + got)) if what != "compared" else got[:1])
                if repos is not None:
                    write(src, [])
        # (that a folder had files: else b takes one that's empty now for one that always was)
        for s in job_sources(a):
            src, dst = note(a, f"had-files.{note_hash(s)}"), note(b, f"had-files.{note_hash(spelled.get(_norm_loc(s), s))}")
            if src.exists() and not dst.exists():
                undo.append((dst, None))
                shutil.copy2(src, dst)
    except OSError:
        hand_over_undo(undo)
        raise
    return undo


def hand_over_undo(undo: list[tuple[Path, bytes | None]]) -> None:
    for f, was in reversed(undo):
        with contextlib.suppress(OSError):
            if was is None:
                f.unlink(missing_ok=True)
            else:
                f.write_bytes(was)


BR_HAND_OVER_SH = r"""cd "$1" 2>/dev/null || exit 0      # (no plan ran here yet: nothing noted)
for f in ".held-$2-"* ".hold-since-$2-"* ".had-files-$2-"*; do
    [ -f "$f" ] || continue
    h=${f##*-}
    case "$f" in
        .held-*) : >> ".held-$3-$h" || exit 1 ;;
        .hold-since-*) t=".hold-since-$3-$h"; : >> "$t" && n=$(grep -vxFf "$t" -- "$f"); [ -z "$n" ] || printf '%s\n' "$n" >> "$t" || exit 1 ;;
        *) [ -e ".had-files-$3-$h" ] || cp -p -- "$f" ".had-files-$3-$h" || exit 1 ;;
    esac
done
exit 0"""


def br_job_hash(job: dict) -> str:
    """A plan's key in the names of root's notes about it (br_script)."""
    return hashlib.sha256(str(job["name"]).encode()).hexdigest()[:12]


def br_notes_hand_over(a: dict, b: dict) -> str:
    """Root's notes about plan a go along to plan b too (as held_hand_over: a merge, a split). Both keep them: a note about a
    repository a plan doesn't have is never looked at. "" = done, else why not. Needs cached sudo."""
    rc, out = _run_quiet(["sudo", "-n", "sh", "-c", BR_HAND_OVER_SH, "sh", BR_CACHE_DIR, br_job_hash(a), br_job_hash(b)], timeout=30)
    return "" if rc == 0 else f"root's notes about backups that are kept couldn't be handed over ({out.strip()[-200:] or 'no answer'})"


def br_not_compared(job: dict) -> list[str] | None:
    """The folders of a plan that were away or empty, and that no run has compared with the backup from before yet. None: couldn't look.
    Needs cached sudo."""
    rc, out = _run_quiet(["sudo", "-n", "sh", "-c", 'cat -- "$1"/.hold-since-"$2"-* 2>/dev/null; exit 0', "sh", BR_CACHE_DIR, br_job_hash(job)], timeout=30)
    if rc != 0:
        return None
    rows = [x.split("\t", 2) for x in out.splitlines()]
    return list(dict.fromkeys(r[2] for r in rows if len(r) == 3 and not r[1].startswith("?")))


# --- ✏️ rename a job: new name for its files and timers, same backups ---
def job_tag(job: dict) -> str:
    """What a job's backups are filed under (restic tag, borg / tar archive prefix). Pinned at a rename, so
    renaming never starts a new history or hides old backups from retention."""
    return job.get("tag") or job["name"]


def rename_backup_job(state: dict, kind: str, job: dict, new: str) -> list[str]:
    """Move a restic / borg / kopia / tar job to a new name: takes away its old script and units (the caller
    writes the new ones), moves its password files, hooks, logs and Kopia configs. Returns notes."""
    old = job["name"]
    notes: list[str] = []
    base = f"restic-backup-{old}" if kind == "restic" else backup_unit_base(kind, old)
    script = SCRIPTS_DIR / f"{base}.sh" if kind == "restic" else backup_script_path(kind, old)
    targets = [job] + list(job.get("extra_repos") or [])
    # What a full disk can refuse comes first, while the job is still whole (OSError = nothing was changed): its password
    # files (only the ones backupmanager made) under the new name, and room for the new script and the settings.
    copies: dict[str, tuple[Path, Path]] = {}      # password_file as saved → (old file, new file)
    files = [script, *(SYSTEMD_USER_DIR / f"{b}.{ext}" for b in (base, check_unit_base(kind, job), drill_unit_base(kind, job))
                       for ext in ("timer", "service"))]
    try:
        with tempfile.TemporaryFile(dir=script.parent if script.parent.is_dir() else CONFIG_DIR) as fh:
            fh.write(b"0" * (2 * len(json.dumps(state)) + (script.stat().st_size if script.is_file() else 0) + 65536))
            fh.flush()
        for pf in dict.fromkeys(t.get("password_file") or "" for t in targets):
            p = Path(os.path.expanduser(pf)) if pf else None
            pre = f"{kind}-" if p and p.name.startswith(f"{kind}-{old}") else ""      # (Borg, Kopia, tar: "kopia-NAME.pass")
            if p and p.is_file() and str(p).startswith(str(CONFIG_DIR)) and p.name.startswith(pre + old):
                rest = p.name[len(pre + old):]
                np = p.with_name(pre + new + rest)
                # (only its own: "web" took web3's file too, and one that another job was pointed at)
                others = [r2 for k2, j2 in all_jobs(state) if j2 is not job and k2 in ("restic", "borg", "kopia", "tar")
                          for r2 in restic_repos(j2) if os.path.expanduser(r2.get("password_file") or "") == str(p)]
                if others or not re.match(r"(\.pass|--|-\d|-[a-z]+-)", rest):
                    notes.append(f"password file kept as it is: {p}" + (" (another job uses it too)" if others else ""))
                    continue
                if any(c == (p, np) for c in copies.values()):
                    copies[pf] = (p, np)       # (the same file, written another way: ~/… and /home/…)
                elif not np.exists():
                    # (copied, not moved: cut off before the settings were saved, they named a file that was gone — and
                    # saving the job again then made up a NEW password)
                    copies[pf] = (p, np)
                    shutil.copy2(p, np)
                    notes.append(f"password file → {np}")
        notes += keep_hand_edits(files, job_title(kind, job), f"before renaming it to {new}")
    except OSError:
        for _p, np in copies.values():
            with contextlib.suppress(OSError):
                np.unlink()
        raise
    # (a password not saved elsewhere yet: the reminder follows the job to its new name)
    state["pw_unsaved"] = [new if x == old else x for x in state.get("pw_unsaved") or []]
    if kind in ("restic", "borg", "tar") and not job.get("tag"):
        job["tag"] = old   # the snapshots / archives keep their old tag / prefix: one history, retention as before
    if kind in ("restic", "borg", "tar"):
        for r in job.get("extra_repos") or []:
            r.setdefault("tag", old)   # its extra destinations too (theirs fell back to the job's name)
    # old units and script
    for u in (f"{base}.timer", f"{base}.service"):
        run_systemctl_user("disable", "--now", u)
        (SYSTEMD_USER_DIR / u).unlink(missing_ok=True)
    script.unlink(missing_ok=True)
    for b in (check_unit_base(kind, job), drill_unit_base(kind, job)):
        run_systemctl_user("disable", "--now", f"{b}.timer")
        for ext in ("timer", "service"):
            (SYSTEMD_USER_DIR / f"{b}.{ext}").unlink(missing_ok=True)
    gen_forget(files)
    old_stem = job_stem(kind, job)
    run_systemctl_user("daemon-reload")
    for t in targets:            # (a file shared by several destinations: the new one for each)
        if t.get("password_file") in copies:
            t["password_file"] = str(copies[t["password_file"]][1])
    gone = list(dict.fromkeys(p for p, _np in copies.values()))
    job["name"] = new
    new_stem = job_stem(kind, job)
    # hooks (pre-backup steps, limits, unlock flags…), logs, Kopia's per-repository configs
    # (names may have dots: "web" never takes the files of another job called "web.x")
    others_stems = [s + "." for s in (job_stem(k2, j2) for k2, j2 in all_jobs(state) if j2 is not job) if s.startswith(old_stem + ".")]
    for d in (HOOKS_DIR,):
        for p in list(d.glob(f"{old_stem}.*")) if d.is_dir() else []:
            if not p.name.startswith(tuple(others_stems)):
                p.rename(p.with_name(new_stem + p.name[len(old_stem):]))
    log_dir, _s = _job_logs(kind, job)
    moved = 0
    for p in list(Path(log_dir).glob(f"{old}-*")) if Path(log_dir).is_dir() else []:
        if re.match(rf"^{re.escape(old)}-\d{{4}}-\d\d-\d\d", p.name):
            p.rename(p.with_name(new + p.name[len(old):]))
            moved += 1
    if moved:
        notes.append(f"{moved} log file(s) kept with it")
    # its own records next to the logs (.<name>.kopia-ignores.<hash>, .files, .skips…): Kopia's says which ignore
    # rules THIS job added — without it the next run clears every ignore rule, yours too
    for p in job_notes(Path(log_dir), old):
        p.rename(p.with_name(f".{new}.{p.name[len(old) + 2:]}"))
    kd = CONFIG_DIR / "kopia"
    for p in list(kd.glob(f"{old}--*.config")) if kind == "kopia" and kd.is_dir() else []:
        if not any(p.name.startswith(j2["name"] + "--") for k2, j2 in all_jobs(state)
                   if k2 == "kopia" and j2 is not job and j2["name"].startswith(old + "--")):
            p.rename(p.with_name(new + p.name[len(old):]))
    # what the app remembers about it
    sizes = state.get("repo_sizes") or {}
    if f"{kind}:{old}" in sizes:
        sizes[f"{kind}:{new}"] = sizes.pop(f"{kind}:{old}")
    for srv in state.get("rest_servers", []):
        srv["jobs"] = [new if x == old else x for x in srv.get("jobs", [])]
    if gone:
        save_state(state)
        for p in gone:
            with contextlib.suppress(OSError):
                p.unlink()
    return notes



