# =========================================================================================
# --- 🔐 BACKUP SECURITY CHECK: recommended safeguards, fixed from here where possible ---
# =========================================================================================
SEC_HOW = {
    "local": "on this computer's own drives",
}


def _dev_of(path: str) -> int | None:
    """st_dev of the nearest existing folder of a local path."""
    p = Path(os.path.expanduser(path))
    for q in [p, *p.parents]:
        try:
            return q.stat().st_dev
        except OSError:
            continue
    return None


def _src_dev(path: str) -> int | None:
    """The disk a folder that's backed up is on. None when it isn't there (a drive not mounted, a container's own path): the
    nearest folder above it would be this computer's main disk, which says nothing about it."""
    try:
        return os.stat(os.path.expanduser(path)).st_dev
    except (FileNotFoundError, NotADirectoryError):
        return None
    except OSError:            # (there, but only root may look)
        return _dev_of(path)


def _is_local_dest(d: str) -> bool:
    return (d or "").startswith(("/", "~"))


def cfgbak_lockins(state: dict) -> list[tuple[dict, tuple[str, str, str]]]:
    """Scheduled config backups whose copies all stay on this computer's own disk: lost with the disk — or worse,
    leaving it only inside a backup repository whose password is in those very archives (you'd need the password
    to get the password). (job, (what, why, fix))"""
    out = []
    home_dev = _dev_of(str(Path.home()))
    for cj in state.get("cfgbak_jobs", []):
        dests = cj.get("dests") or []
        if not dests:
            continue
        here = []
        for d in dests:
            if d.get("source") != LOCAL_SOURCE or d.get("mount"):
                break                               # a remote or a drive of its own: a copy off this disk
            if _dev_of(d.get("folder", "")) not in (home_dev, _dev_of("/")):
                break
            here.append(os.path.realpath(os.path.expanduser(d.get("folder", ""))))
        else:
            cats = set(cj.get("cats") or [])
            pw_cat = {"restic": {"secrets"}, "borg": {"secrets"}, "kopia": {"kopia", "secrets"}, "backrest": {"system"}}

            def off_disk(d: str) -> bool:      # a copy that leaves this computer's own disk
                d = (d or "").removeprefix("rclone:")
                return not _is_local_dest(d) or _dev_of(d) not in (home_dev, _dev_of("/"))
            copies = []                         # (what, is it a lock-in)
            for k, j in all_jobs(state):
                if k in ("restic", "borg", "kopia", "tar"):
                    srcs, places = job_sources(j), [r["repo"] for r in restic_repos(j) if not r.get("disabled")]
                elif k == "backrest":
                    srcs = [p for d in br_dests(j) for p in br_live_paths(d)]
                    places = [d.get("uri", "") for d in br_dests(j) if not d.get("disabled")]
                elif k == "sync":
                    srcs, places = [j.get("source", "")], sync_dests(j)
                else:
                    continue
                srcs = [os.path.realpath(os.path.expanduser(s)) for s in srcs if _is_local_dest(s)]
                if not srcs or not all(any(h == s or h.startswith(s.rstrip("/") + "/") for s in srcs) for h in here):
                    continue
                if not any(off_disk(x) for x in places):
                    continue
                # a lock-in only if the archive holds the password that opens that repository
                copies.append((f"{k} '{j.get('plan_id') or j.get('name') or j.get('label') or j.get('id')}'",
                               bool(pw_cat.get(k, set()) & cats)))
            if not copies:
                out.append((cj, ("its archives stay on this computer's own disk",
                                 "They'd be lost together with the disk they're meant to rebuild.",
                                 "Add a USB drive or a cloud remote as a destination (✏️ Edit the schedule)")))
            elif all(lock for _w, lock in copies):
                out.append((cj, (f"its archives leave this computer only inside {copies[0][0]}",
                                 "That repository is opened with a password kept in these very archives — after a "
                                 "disk failure you'd need the password to get the password.",
                                 "Also send it somewhere else (a USB drive, or a cloud remote — encrypted), or keep "
                                 "the repository passwords in a password manager / on 🔑 the printable password page")))
    return out


def sec_checks(state: dict) -> list[dict]:
    """Recommended safeguards that are missing. Each: {sev, job, kind, ref, what, why, fix, action}.
    action: something this program can do by itself (no cloud-account changes) — or "" for advice only."""
    out: list[dict] = []
    cfg = notify_cfg(state)

    def add(sev, kind, job, what, why, fix, action=""):
        out.append({"sev": sev, "kind": kind, "ref": job, "job": job_title(kind, job) if job else "Everything",
                    "what": what, "why": why, "fix": fix, "action": action})

    root_dev = _dev_of("/")
    for kind, job in all_jobs(state):
        if kind not in ("restic", "borg", "kopia", "tar", "backrest"):
            continue
        if kind == "backrest":
            # (with the plans merged into it, and the real folders, not the names they had inside Backrest's container)
            every = [(d.get("uri") or d.get("repo", ""), d.get("disabled")) for d in br_dests(job)]
            pfs = []
        else:
            reps = restic_repos(job)
            every = [(r["repo"], r.get("disabled")) for r in reps]
            pfs = [os.path.expanduser(r.get("password_file") or "") for r in reps if r.get("password_file")]
        dests = [d for d, off in every if not off]       # (a switched-off one gets no new backups: it protects nothing)
        srcs = list(job_sources(job)) if kind != "backrest" else [p for d in br_dests(job) for p in br_live_paths(d)]
        local = [d for d in dests if _is_local_dest(d)]
        remote = [d for d in dests if not _is_local_dest(d)]
        # 3-2-1: an off-site copy, and more than one copy
        if dests and not remote:
            add("⚠️", kind, job, "No off-site copy — every copy is in this building",
                "A fire, theft or flood takes the computer and the backup drive together.",
                "Add a cloud or other-computer destination (🗂️ Destinations)", "dests")
        elif len(dests) == 1 and remote:
            add("ℹ️", kind, job, "Only one copy, in the cloud",
                "Restoring everything over the internet is slow, and a lost account means no backup.",
                "Add a local drive as a second destination (🗂️ Destinations)", "dests")
        # destination on the same disk as what it protects
        local = [d for d in local if os.path.exists(os.path.expanduser(d))]   # a drive that isn't plugged in: can't tell
        for d in local:
            dd = _dev_of(d)
            if dd is not None and any(_src_dev(s) == dd for s in srcs):
                add("❌", kind, job, f"{d} is on the same disk as the folders it backs up",
                    "When that disk dies, the files and their backup die together.",
                    "Point it at another disk or a USB drive (Edit, or 🗂️ Destinations)", "dests")
        # password stored next to the backup (a switched-off destination's drive still holds both)
        for pf in pfs:
            for d in [d for d, _off in every if _is_local_dest(d) and os.path.exists(os.path.expanduser(d))]:
                ld = os.path.realpath(os.path.expanduser(d))
                if os.path.realpath(pf).startswith(ld.rstrip("/") + "/"):
                    add("❌", kind, job, f"its password file is inside the backup ({pf})",
                        "Whoever has the backup drive also has the key to open it.",
                        "Keep the password file on this computer (the default) and the password in a password "
                        "manager", "")
                elif _dev_of(pf) == _dev_of(d) and _dev_of(d) != root_dev:
                    add("⚠️", kind, job, f"its password file is on the backup drive ({pf})",
                        "A lost or stolen drive carries both the backup and its key.",
                        "Move the password file to this computer's own disk", "")
            try:
                if os.path.exists(pf) and os.stat(pf).st_mode & 0o077:
                    add("❌", kind, job, f"password file {pf} can be read by other users",
                        "Any account on this computer could open your backups.", "Make it private (chmod 600)",
                        f"chmod:{pf}")
            except OSError:
                pass
        # encryption
        if kind == "tar" and not job.get("encrypt"):
            for d in dests:
                if not _is_local_dest(d) and plain_cloud_remote(d):
                    add("❌", kind, job, f"plain, unencrypted archives go to {d}",
                        "The cloud provider (and anyone who gets into that account) can read every file.",
                        "Send them to an encrypted rclone folder (no change at the provider)", "crypt-tar")
                elif _is_local_dest(d):
                    add("ℹ️", kind, job, f"archives on {d} aren't encrypted",
                        "Anyone who picks up that drive can read them.",
                        "Turn on encryption in the job (Edit › Encrypt), or keep the drive locked away", "edit")
        # proof that it can be restored
        if kind in ("restic", "borg", "kopia", "backrest"):
            if not (job.get("check") or {}).get("enabled"):
                add("⚠️", kind, job, "No scheduled repository check",
                    "Damage inside a repository goes unnoticed until the day you need it.",
                    "Check it monthly (reads 5% of the data each time) — one click", "check")
            if not (job.get("drill") or {}).get("enabled"):
                add("⚠️", kind, job, "No scheduled restore drill",
                    "A backup that has never been restored is a hope, not a backup.",
                    "Restore a few random files every month and compare them — one click", "drill")
        # deletion guard (breadcrumbs, mass-delete alert)
        if kind in ("restic", "borg", "kopia", "tar"):
            sp = SCRIPTS_DIR / f"restic-backup-{job['name']}.sh" if kind == "restic" else \
                backup_script_path(kind, job["name"])
            try:
                if sp.exists() and "crumb_guard" not in sp.read_text(errors="replace"):
                    add("⚠️", kind, job, "Older script without the drive / mass-deletion guards",
                        "It could back up an empty mount point or a folder after ransomware emptied it.",
                        "Rewrite the job's files with this version", "regen")
            except OSError:
                pass
    for r in disk_forecast(state):
        if r["days"] is not None and r["days"] < 60:
            add("❌" if r["days"] < 14 else "⚠️", r["kind"], r["job"],
                f"{r['dest']} is full in about {int(r['days'])} days",
                f"{human_size(r['free'])} free, growing {human_size(r['rate'])}/day — then backups stop.",
                "Keep fewer old backups (retention), exclude more, or move to a bigger disk", "")
    # syncs: plain files in the cloud, and mirrors
    for j in state.get("syncs", []):
        for d in sync_dests(j):
            if plain_cloud_remote(d) and j.get("mode") != "bisync" and not remote_trusted(state, d):
                add("⚠️", "sync", j, f"copies plain files to {d}",
                    "The provider can read them (fine for things you'd share anyway).",
                    "Send them to an encrypted rclone folder instead (no change at the provider)", "crypt-sync")
                break
    # everything-wide
    has_channel = bool(discord_channels(state) or cfg.get("desktop") or cfg.get("ntfy_url") or cfg.get("gotify_url") or
                       cfg.get("email_to") or notify_secrets().get("webhook_url"))
    if all_jobs(state) and not has_channel:
        add("⚠️", "", None, "Nobody is told when a backup fails",
            "Backups often stop silently (full disk, expired cloud login) and it's noticed months later.",
            "Set up a notification (Discord, ntfy, Gotify or email)", "notify")
    if all_jobs(state) and not cfg.get("stale_alerts"):
        add("⚠️", "", None, "No alert when a backup hasn't run for days",
            "A job that never starts sends no failure message either.", "Turn on overdue-backup alerts", "stale")
    elif all_jobs(state) and has_channel and not (SYSTEMD_USER_DIR / f"{HEALTH_UNIT}.timer").exists():
        add("⚠️", "", None, "Overdue alerts are on, but their daily timer isn't installed",
            "Nothing actually checks.", "Install the daily check", "stale")
    if all_jobs(state) and not state.get("cfgbak_jobs"):
        add("⚠️", "", None, "backupmanager's own settings aren't backed up",
            "After a reinstall you'd rebuild every job, remote and password path by hand.",
            "Schedule a config backup (to a different place than this computer)", "cfgbak")
    for cj, why in cfgbak_lockins(state):
        add("⚠️", "cfgbak", cj, why[0], why[1], why[2], "cfgbak")
    if all_jobs(state) and not list(Path.home().glob("backupmanager-recovery-sheet-*.html")):
        add("ℹ️", "", None, "No disaster-recovery sheet made yet",
            "If this computer is gone, you need to know where the backups are and how to open them.",
            "Make one and print it (no passwords are written on it)", "sheet")
    rc = Path(os.environ.get("RCLONE_CONFIG") or Path.home() / ".config" / "rclone" / "rclone.conf")
    try:
        if rc.exists():
            if rc.stat().st_mode & 0o077:
                add("❌", "", None, f"{rc} can be read by other users",
                    "It holds the logins to your cloud accounts.", "Make it private (chmod 600)", f"chmod:{rc}")
            if not rc.read_text(errors="replace").startswith("# Encrypted rclone configuration"):
                add("ℹ️", "", None, "rclone.conf is stored unencrypted",
                    "Encrypting it protects copies that leave this computer (a disk taken out, a copy sent "
                    "somewhere). It doesn't keep it from anything running as you: jobs that run on their own need its "
                    "password stored here, which anything running as you can read too. What matters most here: "
                    "only you can read it (checked above).",
                    "How to encrypt it (optional)", "guide-rclone")
    except OSError:
        pass
    if any(k in ("restic", "borg") for k, _j in all_jobs(state)) and not any(
            r.get("append_only") for _k, j in all_jobs(state) if _k in ("restic", "borg", "kopia", "tar")
            for r in restic_repos(j)):
        add("💡", "", None, "Optional: an undeletable copy",
            "Strongest ransomware protection, but nothing can be pruned there — best as an extra copy, not for "
            "everyday backups. Needs a change in the cloud account.", "Read about it (🔒 Ransomware page)", "immutable")
    order = {"❌": 0, "⚠️": 1, "ℹ️": 2, "💡": 3}
    return sorted(out, key=lambda x: order.get(x["sev"], 9))


SEC_SAFE_ACTIONS = ("chmod", "check", "drill", "stale", "regen")


def sec_apply(state: dict, item: dict) -> tuple[bool, str]:
    """Apply a fix that needs no questions. Returns (ok, message)."""
    act, kind, job = item["action"], item["kind"], item["ref"]
    if act.startswith("chmod:"):
        p = act.split(":", 1)[1]
        try:
            os.chmod(p, 0o600)
            return True, f"{p} is private now (600)."
        except OSError as e:
            return False, f"{p}: {e.strerror or e}"
    if act == "check":
        before = job.get("check")
        job["check"] = {**(job.get("check") or {}), "enabled": True,
                        "schedule": (job.get("check") or {}).get("schedule") or CHECK_DEFAULT_SCHEDULE,
                        "percent": (job.get("check") or {}).get("percent", 5)}
        save_state(state)
        ok, msg, _p = install_check(kind, job, state)
        if not ok:         # (never shown as on while nothing runs: the setting goes back to what it was)
            if before is None:
                job.pop("check", None)
            else:
                job["check"] = before
            save_state(state)
            msg += " — so it stays as it was (off)."
        return ok, f"{job['name']}: {msg}"
    if act == "drill":
        before = job.get("drill")
        job["drill"] = {**(job.get("drill") or {}), "enabled": True,
                        "schedule": (job.get("drill") or {}).get("schedule") or "*-*-15 04:10:00"}
        save_state(state)
        ok, msg = install_drill_timer(kind, job)
        if not ok:         # (never shown as on while nothing runs: the setting goes back to what it was)
            if before is None:
                job.pop("drill", None)
            else:
                job["drill"] = before
            save_state(state)
            msg += " — so it stays as it was (off)."
        return ok, f"{job['name']}: {msg}"
    if act == "stale":
        state.setdefault("notify", {})["stale_alerts"] = True
        save_state(state)
        return install_health_timer(state)
    if act == "regen":
        ok, msg = (generate_restic_backup_files(job, state) if kind == "restic" else
                   generate_engine_backup_files(job, state))
        return ok, f"{job['name']}: {msg}"
    return False, "This one needs you — open it for the steps."


RCLONE_ENCRYPT_GUIDE = """Encrypting rclone.conf (optional)

1. Run:  rclone config   →  s  (Set configuration password)  →  a  (add a password)
2. From then on rclone asks for that password — including your scheduled syncs, mounts and backups. Give them
   the password without typing it, e.g. with a password manager or the system keyring:
     export RCLONE_PASSWORD_COMMAND="secret-tool lookup rclone config"
   (store it once with:  secret-tool store --label=rclone rclone config)
   and put that line in each job's environment (systemd: Environment=… in the unit, or a drop-in).
3. If the keyring is locked (nobody logged in), scheduled jobs can't start — that's the trade-off.

To undo: rclone config → s → u (remove the password)."""


