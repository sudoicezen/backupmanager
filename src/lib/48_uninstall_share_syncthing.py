# =========================================================================================
# --- 🧹 CLEAN UNINSTALL: remove everything backupmanager set up — never your backups ---
# =========================================================================================
_OUR_UNIT_GLOBS = ("restic-backup-*", "borg-backup-*", "kopia-backup-*", "tar-backup-*", "backupmanager-*",
                   "rclone-mount-*", "rclone-sync-*", "rclone-bisync-*", "rsync-sync-*")
_OUR_SCRIPT_GLOBS = ("restic-backup-*.sh", "borg-backup-*.sh", "kopia-backup-*.sh", "tar-backup-*.sh",
                     "backupmanager-*.sh")   # (hooks live in the settings folder — your own *.pre.sh here stay)


def _whole_blocks(txt: str, begin: str, end: str) -> bool:
    """At least one block, and every begin line has its own end line after it (sed '/begin/,/end/d' would
    otherwise delete from a stray begin line to the end of the file)."""
    open_ = False
    seen = False
    for ln in txt.splitlines():   # like sed: the marker anywhere in the line
        if begin in ln:
            if open_:
                return False
            open_, seen = True, True
        elif end in ln:
            open_ = False   # (a stray end line with no block open: sed ignores it, so do we)
    return seen and not open_


def _made_by_us(p: Path) -> bool:
    """A file found by its name only (rclone-mount-*.service is what most rclone guides call theirs): ours only if the
    app recorded writing it, or its own words are in it — never a unit or script you wrote yourself."""
    if str(p) in (_gen_db().get("hashes") or {}):
        return True
    try:
        head = p.read_text(errors="replace")[:600]
    except OSError:
        return False
    return "backupmanager" in head.lower() or bool(re.search(
        r"^Description=(Rclone Mount \(|Schedule for |Scheduled Restic Backup Timer \(|Monthly recovery rehearsal|"
        r"(Restic Encrypted|Borg|Kopia|Tar) Backup \()", head, re.M))


def uninstall_plan(state: dict) -> dict:
    """What a clean uninstall removes, and what it leaves alone. Reads only."""
    user_units, root_units, files, root_files = set(), set(), set(), set()
    kept = []
    for kind, job in all_jobs(state):
        try:
            a = job_artifacts(state, kind, job)
        except Exception:  # noqa: BLE001
            continue
        if kind == "mount" and not (job.get("unit_name") or f"rclone-mount-{job['name']}.service").startswith(
                "rclone-mount-"):
            # a mount unit you wrote yourself that backupmanager only found and shows: not ours to delete
            kept.append(f"Your own mount unit {job.get('unit_path') or job.get('unit_name')} (backupmanager only "
                        "showed it)")
            continue
        for x in a["files"]:
            if x["secret"]:
                continue
            (root_files if x["root"] else files).add(x["path"])
            if x["unit"]:
                (root_units if x["scope"] == "system" or x["root"] else user_units).add(x["unit"])
    for g in _OUR_UNIT_GLOBS:
        for p in list(SYSTEMD_USER_DIR.glob(g)) if SYSTEMD_USER_DIR.is_dir() else []:
            if p.suffix in (".service", ".timer", ".path") and str(p) not in files:
                if not _made_by_us(p):
                    kept.append(f"{p} (named like ours, but not made by backupmanager)")
                    continue
                user_units.add(p.name)
                files.add(str(p))
        # (system units: only this user's jobs' — listed above — never every backupmanager-* unit: on a shared
        # computer the others belong to other users)
    for j in state.get("syncs", []):   # (root syncs on a systemd timer: 2026.12.10.229)
        if j.get("trigger") == "cron-root" and sync_scheduler(j) == "timer":
            b = sync_timer_base(j)
            root_units.update({f"{b}.timer", f"{b}.service"})
    for j in state.get("replications", []):
        b = rep_unit_base(j)
        root_units.update({f"{b}.timer", f"{b}.service"})
        root_files.update(str(x) for x in rep_root_files(j))   # root's copies of your SSH key and known_hosts
    ob = f"{OUTBOX_UNIT}-{os.getuid()}"   # the 📮 outbox: its units and root's folder of notes for you
    if Path(f"/etc/systemd/system/{ob}.path").exists():
        root_units.update({f"{ob}.path", f"{ob}.service", f"{ob}.timer"})
        root_files.update({f"/etc/systemd/system/{ob}.{x}" for x in ("path", "service", "timer")})
    # the daily disk health check and its scrub timers (exact names of ours — never anything else in that folder)
    machine = []
    for p in [Path(f"/etc/systemd/system/{DISK_HEALTH_UNIT}.{x}") for x in ("service", "timer")] + \
            list(Path("/etc/systemd/system").glob(f"{DISK_HEALTH_UNIT}-scrub-*")):
        if p.exists():
            root_units.add(p.name)
            root_files.add(str(p))
            if not machine:
                machine.append("the daily disk health check and its scrub timers — they cover the whole computer: "
                               "set them up again if others here rely on them")
    if (ROOT_LIB_DIR / f"{DISK_HEALTH_UNIT}.sh").exists() or root_units & {f"{DISK_HEALTH_UNIT}.timer"}:
        root_files.add(str(ROOT_LIB_DIR / f"{DISK_HEALTH_UNIT}.sh"))
    if Path(ROOT_RCLONE_CONFIG).exists():   # root's copy of your rclone config (root-scheduled syncs)
        root_files.add(str(ROOT_RCLONE_CONFIG))
    root_files.update(str(p) for p in Path(ROOT_SYNC_STATE_DIR).glob(f"rclone-{os.getuid()}-*"))   # (its key files)
    if Path(ROOT_RCLONE_PASS).exists() or Path(ROOT_RCLONE_CONFIG).exists():   # root's copy of its password
        root_files.add(str(ROOT_RCLONE_PASS))
    if outbox_dir().exists():
        root_files.add(str(outbox_dir()))
    for j in state.get("pbs_jobs", []):
        b = pbs_unit_base(j)
        user_units.update({f"{b}.timer", f"{b}.service"})
        files.add(str(SCRIPTS_DIR / f"{b}.sh"))
    for g in _OUR_SCRIPT_GLOBS:
        for p in (list(SCRIPTS_DIR.glob(g)) if SCRIPTS_DIR.is_dir() else []):
            if str(p) in files:
                continue
            if _made_by_us(p):
                files.add(str(p))
            else:
                kept.append(f"{p} (named like ours, but not made by backupmanager)")
    cron_user = [ln for ln in (crontab_read(False)[1] if shutil.which("crontab") else "").splitlines()
                 if CRON_MARK in ln]
    # only whole blocks (begin AND end line): a range with no end would delete the rest of the file
    autostart = [str(f) for f in autostart_rc_files() if f.exists() and
                 _whole_blocks(f.read_text(errors="replace"), AUTOSTART_BEGIN, AUTOSTART_END)]
    for f in autostart_rc_files():   # a block that lost its end line is left alone: say so
        try:
            txt = f.read_text(errors="replace") if f.exists() else ""
        except OSError:
            continue
        for b, e in ((AUTOSTART_BEGIN, AUTOSTART_END), (PATH_BEGIN, PATH_END)):
            if b in txt and not _whole_blocks(txt, b, e):
                kept.append(f"{f}: a backupmanager block there has no end line — remove it by hand (from the line "
                            f"'{b}')")
    keep = ["Every backup, repository, archive and snapshot — wherever they are",
            "rclone's remotes (~/.config/rclone/rclone.conf) and your SSH keys (root's copies of them for "
            "replication ARE removed)",
            "Passwords and logins in /etc/backupmanager (Backrest plans, network shares): needed to open those "
            "backups — remove that folder yourself when you're sure",
            "Lines in /etc/fstab (your disk / share mounts) — they're ordinary system settings",
            f"Logs in {SCRIPTS_DIR / 'logs'}", "Anything on other machines (rest-server, replicas, the lab)", *kept]
    return {"user_units": sorted(user_units), "root_units": sorted(root_units),
            "files": sorted(f for f in files if os.path.exists(f) or f.endswith((".timer", ".service"))),
            "root_files": sorted(root_files),   # (only this user's: ROOT_LIB_DIR may hold other users' jobs)
            "cron_root_ids": [j["id"] for j in state.get("syncs", []) if j.get("trigger") == "cron-root"],
            # (each ZFS replication holds its last base: let go, or those snapshots could never be removed)
            "rep_holds": [(f"{REP_PREFIX}-job-{j['name']}", j["source"]) for j in state.get("replications", [])
                          if j.get("fs") == "zfs" and not rep_names_problem(j)],
            "cron_user": cron_user, "autostart": autostart, "keep": keep, "machine_wide": machine,
            "path_rc": [str(f) for f in autostart_rc_files() if f.exists() and
                        _whole_blocks(f.read_text(errors="replace"), PATH_BEGIN, PATH_END)]}


def uninstall_script(plan: dict, remove_config: bool, remove_app: bool, app_path: str = "") -> str:
    q = shlex.quote
    L = ["#!/usr/bin/env bash", "# backupmanager: clean uninstall — removes what backupmanager set up. Your backups "
         "are NOT touched.", "set -u"]
    if plan["user_units"]:
        L += ["# timers and services of your user", "for u in " + " ".join(q(u) for u in plan["user_units"]) + "; do",
              '    systemctl --user disable --now "$u" >/dev/null 2>&1; done']
    if plan["files"]:
        L += ["rm -f " + " ".join(q(f) for f in plan["files"])]
    L += ["systemctl --user daemon-reload"]
    if plan["cron_user"]:
        L += [f"crontab -l 2>/dev/null | grep -vF {q(CRON_MARK)} | crontab -"]
    # the .bak copy is made once, before the first change (a second sed -i.bak would overwrite it with a copy
    # that's already missing the first block)
    for f in sorted(set(plan["autostart"]) | (set(plan.get("path_rc") or []) if remove_app else set())):
        L += [f"[ -e {q(f + '.bak-backupmanager')} ] || cp -p {q(f)} {q(f + '.bak-backupmanager')}"]
    for f in plan["autostart"]:
        L += [f"sed -i {q('/' + re.escape(AUTOSTART_BEGIN).replace('/', chr(92) + '/') + '/,/' + re.escape(AUTOSTART_END).replace('/', chr(92) + '/') + '/d')} {q(f)}"]
    if plan["root_units"] or plan["root_files"]:
        L += ["# system-wide parts (sudo)"]
        if plan["root_units"]:
            L += ["for u in " + " ".join(q(u) for u in plan["root_units"]) + "; do",
                  '    sudo systemctl disable --now "$u" >/dev/null 2>&1; done']
        for tag, src in plan.get("rep_holds") or []:
            L += [f"sudo zfs list -H -t snapshot -o name -d 1 {q(src)} 2>/dev/null | grep '@{REP_PREFIX}-' | "
                  f"while read -r s; do sudo zfs release {q(tag)} \"$s\" 2>/dev/null; done"]
        L += ["sudo rm -rf " + " ".join(q(f) for f in plan["root_files"] +
                                        [f"/etc/systemd/system/{u}" for u in plan["root_units"]]),
              "sudo systemctl daemon-reload",
              # (this user's jobs' lines only; read first — a read that failed (sudo cancelled) must never write
              # an empty crontab over root's other lines)
              *([f"CT=$(sudo crontab -u root -l 2>/dev/null) && grep -qF {q(CRON_MARK)} <<< \"$CT\" && "
                 f"printf '%s\\n' \"$CT\" | grep -vE {q('(' + '|'.join(re.escape(CRON_MARK + i) + '$' for i in plan['cron_root_ids']) + ')')} | sudo crontab -u root -"]
                if plan.get("cron_root_ids") else [])]
    if remove_config:
        L += ["# settings, password files and the program's own Python packages",
              f"rm -rf {q(str(CONFIG_DIR))}"]
    if remove_app and app_path:
        L += [f"rm -f {q(app_path)}"]
    if remove_app:   # the `backupmanager` command and its copy, and the PATH line added for it
        c = q(str(CENTRAL_CMD))
        L += [f"{{ [ -L {c} ] || {{ [ -f {c} ] && grep -qF {q(LAUNCHER_MARK)} {c}; }}; }} && rm -f {c}",
              f"rm -f {q(str(CENTRAL_SCRIPT))} {q(str(CENTRAL_DIR / 'backupmanager.py.bak'))} "
              f"{q(str(CENTRAL_DIR / '__pycache__'))}/backupmanager.*.pyc"]
        rng = '/' + re.escape(PATH_BEGIN).replace('/', chr(92) + '/') + '/,/' + \
            re.escape(PATH_END).replace('/', chr(92) + '/') + '/d'
        for f in plan.get("path_rc") or []:
            L += [f"sed -i {q(rng)} {q(f)}"]
    L += ['echo "backupmanager is removed. Your backups are untouched."']
    return "\n".join(L) + "\n"

# --- 📤 copy one job to another computer (a small JSON file) ---
JOB_EXPORT_KINDS = ("restic", "borg", "kopia", "tar", "sync")


def export_job_bundle(kind: str, job: dict, with_password: bool) -> dict:
    b = {"backupmanager_job": 1, "version": APP_VERSION, "kind": kind, "from": socket.gethostname(),
         "job": json.loads(json.dumps(job))}
    if with_password and kind != "sync":
        pws = {}
        for r in restic_repos(job):
            pf = os.path.expanduser(r.get("password_file") or "")
            if pf and os.path.isfile(pf):
                try:
                    pws[r["repo"]] = Path(pf).read_text().rstrip("\n")
                except OSError:
                    pass
        b["passwords"] = pws
    return b


def import_job_bundle(state: dict, bundle: dict) -> tuple[str, dict, list[str]]:
    """Adds the job to state (renamed if the name is taken); returns (kind, job, notes). Doesn't write files."""
    if bundle.get("backupmanager_job") != 1 or bundle.get("kind") not in JOB_EXPORT_KINDS:
        raise ValueError("This isn't a backupmanager job file.")
    kind, job, notes = bundle["kind"], bundle["job"], []
    if not isinstance(job, dict):
        raise ValueError("This isn't a backupmanager job file.")
    # (a job file is someone else's text: what it says goes into scripts, unit files and crontabs — so nothing in it
    # is used as it is. Commands it would run first are never taken over unseen, a schedule is plain timer text, and
    # a sync arrives to be run by hand until you give it a schedule in its editor (which checks it))
    steps = [st for st in job.get("pre_steps") or [] if isinstance(st, dict)]
    if any(st.get("type") == "command" for st in steps):
        notes.append("⚠️ Its own commands to run before each backup weren't imported — add them in the job's "
                     "pre-backup steps if you want them (you'll see what they do there).")
    job["pre_steps"] = [st for st in steps if st.get("type") != "command"]
    sched = str(job.get("schedule") or "")
    if sched and not re.fullmatch(r"[A-Za-z0-9*:,./~ -]{1,80}", sched):
        job["schedule"] = "daily"
        notes.append("⚠️ Its schedule wasn't plain timer text — set to daily; change it in the job's editor.")
    if kind == "sync":
        ids = {j.get("id") for j in state.get("syncs", [])}
        job["id"] = make_sync_id(job, ids)          # (never the file's own id: it names units and crontab lines)
        if job.get("trigger") != "manual":
            notes.append("It runs by hand until you give it a schedule (its editor) — nothing runs on its own yet.")
        job["trigger"] = "manual"
        set_sync_dests(job, sync_dests(job))   # (its own list only while it matches its dest — never a stale one)
        state.setdefault("syncs", []).append(job)
    else:
        names = {j["name"] for k, j in all_jobs(state) if k in ("restic", "borg", "kopia", "tar")}
        job["name"] = sanitize_slug(str(job.get("name") or "")) or "imported"   # (from a file: it names files here)
        base, n = job["name"], 2
        while job["name"] in names:
            job["name"], n = f"{base}-{n}", n + 1
        if job["name"] != base:
            notes.append(f"Renamed to {job['name']} ({base} exists here).")
        pws = bundle.get("passwords") or {}
        # (password files any job here uses: an imported password never goes over one — nor over a file a removed
        # job left behind, the only key to its backups)
        used = {os.path.expanduser(r2.get("password_file") or "") for _k, j2 in all_jobs(state)
                if _k in ("restic", "borg", "kopia", "tar") for r2 in restic_repos(j2)}
        stem = job["name"] if kind == "restic" else f"{job.get('engine') or kind}-{job['name']}"
        for i, r in enumerate(restic_repos(job)):
            target = job if i == 0 else job["extra_repos"][i - 1]
            if r["repo"] in pws:
                RESTIC_SECRETS_DIR.mkdir(parents=True, exist_ok=True)
                want, m = f"{stem}{'' if i == 0 else '-' + str(i + 1)}", 2
                pf = RESTIC_SECRETS_DIR / f"{want}.pass"
                while pf.exists() or str(pf) in used:
                    pf, m = RESTIC_SECRETS_DIR / f"{want}-imported-{m}.pass", m + 1
                used.add(str(pf))
                fd = os.open(pf, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
                with os.fdopen(fd, "w") as fh:
                    fh.write(pws[r["repo"]] + "\n")
                target["password_file"] = str(pf)
            elif r.get("password_file") and not os.path.isfile(os.path.expanduser(r["password_file"])):
                notes.append(f"⚠️ No password for {r['repo']} — put it in {r['password_file']} before the first run.")
            target["import_existing"] = True       # the repository exists already: never initialise a new one
        (state.setdefault("restic_jobs", []) if kind == "restic" else state.setdefault("backup_jobs", [])).append(job)
    missing = [s for s in (job_sources(job) if kind != "sync" else [job.get("source", "")])
               if s and s.startswith("/") and not os.path.exists(s)]
    if missing:
        notes.append("⚠️ Not on this computer: " + ", ".join(missing) + " — edit the job if the folders are elsewhere.")
    return kind, job, notes


# --- 🔑 the printable password page (the recovery sheet's other half) ---
def password_sheet(state: dict) -> list[tuple[str, str, str]]:
    """(what, where it's used, the secret) for every password backupmanager knows. Reads only."""
    rows: list[tuple[str, str, str]] = []
    seen: set[tuple[str, str]] = set()
    for kind, job in all_jobs(state):
        if kind not in ("restic", "borg", "kopia", "tar"):
            continue
        for r in restic_repos(job):
            pf = os.path.expanduser(r.get("password_file") or "")
            if not pf or (pf, r["repo"]) in seen:
                continue
            seen.add((pf, r["repo"]))
            try:
                pw = Path(pf).read_text().strip()
            except OSError:
                pw = f"(couldn't read {pf})"
            rows.append((f"{kind} repository", f"{job['name']} → {r['repo']}", pw))
            if r.get("env_file"):
                env = read_env_file(r["env_file"])
                if env.get("RESTIC_REPOSITORY"):
                    rows.append(("server login", r["repo"], env["RESTIC_REPOSITORY"]))
    for j in state.get("backrest_jobs", []):
        for d in br_dests(j):     # a merged plan: every destination has its own password
            rc, out = _run_quiet(["sudo", "-n", "cat", f"{BR_SECRET_DIR / d['name']}.pass"], timeout=10)
            rows.append(("restic repository (Backrest plan)", f"{d.get('plan_id') or j['name']} → {d.get('uri')}",
                         out.strip() if rc == 0 else "(needs sudo — unlock it first)"))
    for j in state.get("pbs_jobs", []):
        try:
            rows.append(("Proxmox Backup Server", j["repository"], Path(j["password_file"]).read_text().strip()))
        except OSError:
            pass
    if shutil.which("rclone"):
        for name, cfg in rclone_config_dump().items():
            if cfg.get("type") != "crypt":
                continue
            for k, what in (("password", "password"), ("password2", "salt (password2)")):
                if cfg.get(k):
                    rc, out = _run_quiet(["rclone", "reveal", cfg[k]], timeout=10)
                    rows.append((f"rclone encrypted remote — {what}", f"{name}: on {cfg.get('remote', '')}",
                                 out.strip() if rc == 0 else "(rclone reveal failed)"))
    return rows


def password_sheet_html(rows: list[tuple[str, str, str]]) -> str:
    import html as _h
    tr = "".join(f"<tr><td>{_h.escape(a)}</td><td>{_h.escape(b)}</td><td class='pw'>{_h.escape(c)}</td></tr>"
                 for a, b, c in rows)
    return (f"<!DOCTYPE html><html><head><meta charset='utf-8'><title>backupmanager passwords — "
            f"{_h.escape(socket.gethostname())}</title><style>body{{font-family:sans-serif;margin:2em}}"
            "table{border-collapse:collapse;width:100%}td,th{border:1px solid #999;padding:.4em;vertical-align:top}"
            ".pw{font-family:monospace;font-size:1.1em;word-break:break-all}.warn{border:2px solid #c00;padding:.6em}"
            "</style></head><body>"
            f"<h1>🔑 Backup passwords — {_h.escape(socket.gethostname())}</h1>"
            f"<p>Printed {time.strftime('%Y-%m-%d %H:%M')}. With the disaster-recovery sheet this is everything "
            "needed to open your backups without this computer.</p>"
            "<p class='warn'><b>Keep this page somewhere safe and away from the computer</b> (a safe, a sealed "
            "envelope with someone you trust). Anyone holding it, plus your backups, can read your files. "
            "Delete the file after printing.</p>"
            f"<table><tr><th>What</th><th>Used for</th><th>Password / key</th></tr>{tr}</table>"
            "</body></html>")


# --- 🔄 Syncthing: continuous two-way sync between your devices, set up with its own command line ---
def syncthing_cli(*args: str, timeout: int = 20) -> tuple[int, str]:
    return _run_quiet(["syncthing", "cli", *args], timeout=timeout)


def syncthing_status() -> dict:
    st = {"installed": bool(shutil.which("syncthing")), "running": False, "id": "", "folders": [], "devices": []}
    if not st["installed"]:
        return st
    st["running"] = run_systemctl_user("is-active", "syncthing.service")[1].strip() == "active"
    rc, out = syncthing_cli("show", "system")
    if rc == 0:
        try:
            st["id"] = json.loads(out).get("myID", "")
            st["running"] = True
        except ValueError:
            pass
    if st["running"]:
        rc, out = syncthing_cli("config", "dump-json", timeout=30)
        try:
            cfg = json.loads(out) if rc == 0 else {}
        except ValueError:
            cfg = {}
        st["folders"] = cfg.get("folders") or []
        st["devices"] = [d for d in cfg.get("devices") or [] if d.get("deviceID") != st["id"]]
        st["problems"] = syncthing_folder_problems(st["folders"], cfg.get("gui") or {})
    return st


def syncthing_folder_problems(folders: list[dict], gui: dict) -> dict:
    """Per folder: files that didn't sync, and why — {folder id: {"state", "pull_errors", "need", "errors":
    [(path, why)]}}, from Syncthing's own REST API on this computer (its key from its own settings, sent in a header,
    never shown). Folders without a problem are left out; {} when Syncthing can't be asked."""
    import urllib.request
    import socket as _so
    import time as _t
    key = str(gui.get("apiKey") or "")
    addr = str(gui.get("address") or "127.0.0.1:8384")
    if not key or addr.startswith(("/", "unix")) or ":" not in addr:
        return {}
    host, _sep, port = addr.rpartition(":")
    if not port.isdigit():
        return {}
    if host in ("", "0.0.0.0", "[::]", "::"):
        host = "127.0.0.1"
    try:   # (this computer only: the key never goes to an address this computer doesn't hold — a LAN IP that moved,
        fam = _so.AF_INET6 if host.startswith("[") else _so.AF_INET   # a name DNS points elsewhere)
        with _so.socket(fam, _so.SOCK_STREAM) as t_:
            t_.bind((host.strip("[]"), 0))
    except OSError:
        return {}
    deadline = _t.monotonic() + 15   # (the whole check: a slow Syncthing never holds the Doctor for minutes)
    base = f"{'https' if gui.get('useTLS') else 'http'}://{host}:{port}"
    import ssl
    ctx = ssl._create_unverified_context() if gui.get("useTLS") else None   # (its own certificate, on this computer)

    def get(path: str):
        req = urllib.request.Request(base + path, headers={"X-API-Key": key, "User-Agent": "backupmanager"})
        with urllib.request.urlopen(req, timeout=5, context=ctx) as r:
            return json.loads(r.read(2_000_000) or b"null")
    out: dict = {}
    for f in folders:
        fid = urllib.parse.quote(str(f.get("id") or ""))
        if not fid or f.get("paused"):
            continue
        if _t.monotonic() > deadline:
            break
        try:
            stat = get(f"/rest/db/status?folder={fid}") or {}
            errs = (get(f"/rest/folder/errors?folder={fid}&perpage=50") or {}).get("errors") or []
        except Exception:   # noqa: BLE001 — (not reachable now: nothing said rather than a wrong "all fine")
            return {}
        pe, state = int(stat.get("pullErrors") or 0), str(stat.get("state") or "")
        if pe or errs or state == "error":
            out[f["id"]] = {"state": state, "pull_errors": pe, "need": int(stat.get("needTotalItems") or 0),
                            "errors": [(str(e.get("path") or ""), str(e.get("error") or ""))[:2] for e in errs]}
    return out

# ✋ Hand-edit protection around every generator that writes a job's script / units
generate_restic_backup_files = _guard(lambda job, state, *a, **k: ("restic", job, state), generate_restic_backup_files)
generate_engine_backup_files = _guard(lambda job, state, *a, **k: (job.get("engine", "borg"), job, state),
                                      generate_engine_backup_files)
apply_sync_job = _guard(lambda state, job, *a, **k: ("sync", job, state), apply_sync_job)
install_br_job = _guard(lambda job, *a, **k: ("backrest", job, {}), install_br_job)
generate_snapshot_job = _guard(lambda job, *a, **k: ("snapshot", job, {}), generate_snapshot_job)
write_cfgbak_job_units = _guard(lambda job, *a, **k: ("cfgbak", job, {}), write_cfgbak_job_units)
generate_mount_service = _guard(lambda mount, *a, **k: ("mount", mount, {}), generate_mount_service)


try:
    from textual.command import Hit, Provider
except ImportError:   # very old Textual: no command palette
    Hit = Provider = None
try:
    from textual.command import DiscoveryHit
except ImportError:
    DiscoveryHit = None


def palette_entries(app) -> list[tuple[str, object, str]]:
    """Ctrl+P: every page in the menu and every button on those pages, as (text, function, hint)."""
    cats = dict((cid, name) for name, cid in MENU_CATEGORIES)
    labels: dict[str, str] = {}
    for cid, items in CATEGORY_UTILITIES.items():
        for label, vid in items:
            if vid not in HIDDEN_VIEWS and not vid.startswith("addon:"):   # (add-ons: their own entries below)
                labels.setdefault(vid, f"{cats.get(cid, '').strip()} › {label}" if cats.get(cid) else label)
    for vid, label in SUB_VIEW_LABELS.items():
        if vid not in HIDDEN_VIEWS:
            labels.setdefault(vid, label)
    labels.pop("view-addon", None)     # (opened through its add-on: one entry per add-on below)
    out = [(f"Go to: {lbl}", (lambda v=vid: app._switch_to_view(v)), "page") for vid, lbl in labels.items()]
    for key, mod in list(LOCAL_PLUGINS.items()):    # 🧩 add-ons: their page, and each thing they can do
        title = str((getattr(mod, "PLUGIN", {}) or {}).get("title") or key)
        out.append((f"Go to: 🧩 Add-ons › {title}", (lambda k=key: app._addon_open(k)), "add-on"))
        acts = plugin_call(mod, "actions", app, default=[]) or []
        for a in acts if isinstance(acts, (list, tuple)) else []:
            if isinstance(a, (list, tuple)) and len(a) == 2 and callable(a[1]):
                out.append((f"{title}: {a[0]}", app._addon_guard(key, a[1]), "add-on"))
    try:
        base = app.screen_stack[0]
        panes = list(base.query(".view-pane"))
    except Exception:  # noqa: BLE001
        panes = []
    for pane in panes:
        vid = pane.id or ""
        if vid not in labels:
            continue
        short = labels[vid].split(" › ")[-1]
        seen = set()
        for b in (w for w in (pane.all_widgets() if hasattr(pane, "all_widgets") else pane.query("*"))
                  if isinstance(w, Button)):       # (a page not built yet: its buttons all the same)
            if not b.id or b.id.startswith("btn-actions-") or b.disabled:
                continue
            text = re.sub(r"\s+", " ", str(b.label)).strip()
            if not text or text in seen:
                continue
            seen.add(text)
            out.append((f"{text}  ({short})", (lambda v=vid, bid=b.id: app._palette_press(v, bid)), "button"))
    return out


if Provider is not None:
    class BMCommands(Provider):
        """Jump to any page, or press any button, by typing part of its name."""

        async def search(self, query: str):
            matcher = self.matcher(query)
            for text, fn, hint in palette_entries(self.app):
                score = matcher.match(text)
                if score > 0:
                    yield Hit(score, matcher.highlight(text), fn,
                              help="open this page" if hint == "page" else "press this button")

        if DiscoveryHit is not None:
            async def discover(self):
                for text, fn, hint in palette_entries(self.app):
                    if hint == "page":
                        yield DiscoveryHit(text, fn, help="open this page")


