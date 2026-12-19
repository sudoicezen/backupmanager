# =========================================================================================
# --- 📋 ALL MY BACKUPS: every job of every kind in one table ---
# =========================================================================================
HUB_TOOL = {"restic": "restic", "borg": "borg", "kopia": "kopia", "tar": "tar", "backrest": "restic ⟵ Backrest",
            "pbs": "Proxmox Backup", "replication": "replication", "snapshot": "snapshots"}


_DAYS = {"mon": "Mondays", "tue": "Tuesdays", "wed": "Wednesdays", "thu": "Thursdays", "fri": "Fridays",
         "sat": "Saturdays", "sun": "Sundays"}


def schedule_words(sched: str) -> str:
    """A schedule in plain words: "*-*-* 01:30:00" → "every day at 1:30", "Sun *-*-* 03:00:00" → "Sundays at 3:00",
    a cron line "0 2 * * *" → "every day at 2:00". Anything else is shown as it is."""
    s = str(sched or "").strip()
    if not s:
        return "—"
    for tail in (" ⏸ timer off", " (timer off)"):      # (a note the app adds: kept, the rest in words)
        if s.endswith(tail):
            return schedule_words(s[:-len(tail)]) + tail
    low = s.lower()
    if low in ("daily", "hourly", "weekly", "monthly", "minutely"):
        return {"daily": "every day (at midnight)", "hourly": "every hour", "weekly": "every week (Monday)",
                "monthly": "every month (the 1st)", "minutely": "every minute"}[low]

    def hm(h: str, m: str) -> str:
        return f"{int(h)}:{int(m):02d}" if h.isdecimal() and m.isdecimal() else ""
    m = re.fullmatch(r"\*-\*-\* 0{0,2}/(\d+):(\d{2})(?::\d{2})?", s)            # (every N hours)
    if m and int(m.group(1)) > 0:
        return f"every {int(m.group(1))} hours"
    m = re.fullmatch(r"\*-\*-01/(\d+) (\d{1,2}):(\d{2})(?::\d{2})?", s)       # (every N days)
    if m and int(m.group(1)) > 0:
        return f"every {int(m.group(1))} days at {hm(m.group(2), m.group(3))}"
    m = re.fullmatch(r"\*-\*-(01(?:,\d\d)+) (\d{1,2}):(\d{2})(?::\d{2})?", s)       # (the same, its days written out)
    if m:
        d = [int(x) for x in m.group(1).split(",")]
        if len({b - a for a, b in zip(d, d[1:])}) == 1:
            return f"every {d[1] - d[0]} days at {hm(m.group(2), m.group(3))}"
    m = re.fullmatch(r"(?:([A-Za-z]{3})(?:\.\.([A-Za-z]{3}))? )?\*-\*-(\*|\d{1,2}) (\d{1,2}|\*):(\d{2})(?::\d{2})?", s)
    if m:
        d1, d2, day, h, mi = m.groups()
        if d1 and day != "*":          # (a weekday AND a day of the month: said as written)
            return s
        if h == "*":
            return "every hour" if mi == "00" else f"every hour at :{mi}"
        at = f"at {hm(h, mi)}"
        if day != "*":
            n = int(day)
            suf = "th" if 11 <= n <= 13 else {1: "st", 2: "nd", 3: "rd"}.get(n % 10, "th")
            return f"every month on the {n}{suf} {at}"
        if d1 and d2:
            return f"{d1.capitalize()}–{d2.capitalize()} {at}"
        if d1:
            return f"{_DAYS.get(d1.lower(), d1)} {at}"
        return f"every day {at}"
    m = re.fullmatch(r"\*:0/(\d+)(?::00)?", s)
    if m and int(m.group(1)) > 0:
        return f"every {int(m.group(1))} minutes"
    m = re.fullmatch(r"(\d{1,2}) (\d{1,2}) \* \* (\*|[0-7])", s)      # (cron: minute hour * * weekday)
    if m:
        mi, h, wd = m.groups()
        at = f"at {hm(h, mi)}"
        if wd == "*":
            return f"every day {at}"
        return f"{list(_DAYS.values())[(int(wd) - 1) % 7]} {at}"
    return s


def hub_rows(state: dict) -> list[dict]:
    """One entry per backup job, whatever made it: {kind, job, name, tool, what, where[], schedule, root}."""
    out = []
    for kind, j in all_jobs(state):
        if kind in ("restic", "borg", "kopia", "tar"):
            reps = restic_repos(j)
            out.append({"kind": kind, "job": j, "name": j["name"], "tool": HUB_TOOL[kind], "what": sources_display(j),
                        "where": [r["repo"] + (" (off)" if r.get("disabled") else "") for r in reps],
                        "schedule": (j.get("schedule") or "manual") + (" ⏸ timer off" if j.get("timer_enabled")
                                                                       is False else ""), "root": False})
        elif kind == "backrest":
            out.append({"kind": kind, "job": j, "name": j.get("plan_id") or j["name"], "tool": HUB_TOOL[kind],
                        "what": ", ".join(br_live_paths(j)),
                        "where": [d["uri"] + (" (off)" if d.get("disabled") else "") for d in br_dests(j)],
                        "schedule": (j.get("schedule") or "manual") + (" ⏸ timer off" if j.get("timer_enabled")
                                                                       is False else ""), "root": True})
    for j in state.get("pbs_jobs", []):
        out.append({"kind": "pbs", "job": j, "name": j["name"], "tool": HUB_TOOL["pbs"], "what": ", ".join(j["sources"]),
                    "where": [j["repository"]], "schedule": j.get("schedule") or "manual", "root": False})
    for j in state.get("replications", []):
        out.append({"kind": "replication", "job": j, "name": j["name"], "tool": f"{j['fs']} {HUB_TOOL['replication']}",
                    "what": j["source"], "where": [f"{j['host']}:{j['target']}"], "schedule": j.get("schedule") or
                    "manual", "root": True})
    for j in state.get("snapshot_jobs", []):
        out.append({"kind": "snapshot", "job": j, "name": j["name"], "tool": f"{j.get('fs', 'zfs')} {HUB_TOOL['snapshot']}",
                    "what": j.get("target", ""), "where": [f"on the same disk (keeps {j.get('keep', '?')})"],
                    "schedule": j.get("schedule") or "manual", "root": True})
    return out


def hub_new_backup_advice(what: str, where: str) -> list[tuple[str, str, str]]:
    """(tool id, title, why) — the recommended one first — for 'what do you want to protect, and where to'."""
    if what == "system":
        return [("clonezilla", "Clonezilla disk image", "a whole disk, bootable system and all, restored in one go"),
                ("restic", "restic (files only)", "if the files are enough — reinstall the system, then restore")]
    if what == "pool":
        recs = [("snapshot", "ZFS / Btrfs snapshots", "instant undo on the same disk, every hour, almost no space"),
                ("replication", "Replication to another machine", "a ready-to-use copy elsewhere, only changes sent")]
        return recs + [("restic", "restic", "plus an encrypted copy in the cloud for a disaster")]
    if what == "pbs":
        return [("pbs", "Proxmox Backup Server job", "your PBS keeps, deduplicates and verifies it")]
    base = [("restic", "restic", "encrypted, deduplicated, any cloud via rclone, a USB drive or your own server"),
            ("borg", "borg", "the fastest over SSH (a NAS, rsync.net, BorgBase, Hetzner)"),
            ("kopia", "kopia", "like restic, with built-in compression and policies"),
            ("tar", "tar archives", "plain archives anyone can open — no special program needed to restore")]
    if where == "ssh":
        base.insert(0, base.pop(1))
    if where == "anyone":
        base.insert(0, base.pop(3))
    return base



def monthly_report(state: dict) -> tuple[str, int]:
    """A month in review: per job — runs, failures, last success, size and growth, last check/drill."""
    rows = backup_health(state)
    lines, nbad = [], 0
    tot = 0
    for r in rows:
        n, bad = month_runs(r["kind_raw"], r["job"])
        flag = health_flag(r)
        if flag in ("❌", "⚠️") or bad:
            nbad += 1
        tot += r["size"] or 0
        lines.append(f"{flag} {r['name']} ({r['kind']})\n"
                     f"     {n} run(s) this month" + (f", ❌ {bad} failed" if bad else ", none failed") +
                     f" · last success {fmt_age(r['age'])}"
                     + (f"\n     size {human_size(r['size'])}" + (f" ({r['growth']})" if r["growth"] else "")
                        if r["size"] else "")
                     + (f"\n     {r['check']}" if r["check"] else "\n     ⚠️ no check / restore drill on record"))
    syncs = state.get("syncs", [])
    look = needs_a_look(state)      # (the syncs too: they were only counted, and "all healthy" was said of one that failed every time)
    nbad += len(look)
    paused = sum(bool(isinstance(j, dict) and j.get("paused")) for j in syncs)
    # (a job that never ran or isn't checked, a paused sync: no problem known isn't healthy)
    sure = not paused and all(health_flag(r) in ("✅", "⏳") for r in rows)
    head = (f"{len(rows)} backup job(s), {len(syncs)} sync(s)" + (f" ({paused} paused)" if paused else "") +
            (f", {human_size(tot)} stored" if tot else "") +
            (f" — {nbad} need attention" if nbad else " — all healthy" if sure else " — no problem found") + "\n\n")
    tips = []
    if rows and not any("drill" in (r["check"] or "") for r in rows):
        tips.append("💡 No restore drill this month — a drill proves the backups can actually be restored.")
    fc = [r for r in disk_forecast(state, remote=True) if r["days"] is not None or r["free"] is not None]
    fct = ("\n\n💾 Space at the destinations:\n" + forecast_text(fc)) if fc else ""
    lr = limit_rows(state)
    if lr:
        fct += "\n\n📐 Your storage limits:\n" + limit_text(lr)
    if look:
        lines += ["", "Also needs a look:"] + [f"⚠️ {x}" for x in look]
    return head + ("\n".join(lines) or "No backup jobs.") + fct + ("\n\n" + "\n".join(tips) if tips else ""), nbad


# --- repository sizes ---
def _measure_env(r: dict) -> dict:
    """What a repository needs to be reached without you: its own login file (B2 / S3 keys, a rest-server login) and
    an encrypted rclone config's stored password — and never a password question (in a timer it would wait for ever)."""
    env = {**os.environ, **read_env_file(r.get("env_file") or ""), "RCLONE_ASK_PASSWORD": "false"}
    if not env.get("RCLONE_CONFIG_PASS"):
        with contextlib.suppress(OSError):
            pw = RCLONE_PASS_FILE.read_text().rstrip("\r\n")
            if pw:
                env["RCLONE_CONFIG_PASS"] = pw
    return env


def measure_repo_size(kind: str, job: dict, timeout: int = 1800) -> int | None:
    try:
        if kind == "restic":
            r = restic_repos(job)[0]
            # (--no-lock: it only reads — a lock held while it reads every snapshot could make a running backup's
            # prune give up waiting)
            out = subprocess.run(["restic", "--no-lock", "stats", "--mode", "raw-data", "--json"], capture_output=True,
                                 text=True, timeout=timeout, stdin=subprocess.DEVNULL,
                                 env={"RESTIC_REPOSITORY": r["repo"], **_measure_env(r),      # (a login file may name the address)
                                      "RESTIC_PASSWORD_FILE": r["password_file"]}).stdout
            return int(json.loads(out[out.index("{"):]).get("total_size"))
        if kind == "backrest":   # as root, with root's own copies and login file (nothing secret on the command line)
            br_ensure_root_files(job)
            rc, out = _run_quiet(restic_ctx_cmd(_br_drill_ctx(job, job), "stats", "--mode", "raw-data", "--json"),
                                 timeout=1800)
            return int(json.loads(out[out.index("{"):]).get("total_size")) if rc == 0 else None
        if kind == "borg":
            r = restic_repos(job)[0]
            out = subprocess.run(["borg", "info", "--json"], capture_output=True, text=True, timeout=1800,
                                 env={**os.environ, "BORG_REPO": r["repo"], "BORG_PASSCOMMAND": f"cat {shlex.quote(r['password_file'])}",
                                      "BORG_RELOCATED_REPO_ACCESS_IS_OK": "yes"}).stdout
            st = json.loads(out)["cache"]["stats"]
            return int(st.get("unique_csize") or st.get("total_unique_csize") or 0)
        if kind == "tar":
            repo = restic_repos(job)[0]["repo"]
            if repo.startswith("/"):
                return sum(f.stat().st_size for f in Path(repo).glob(f"{job_tag(job)}-*.tar*"))
            out = subprocess.run(["rclone", "size", "--json", "--include", f"{job_tag(job)}-*.tar*", repo],
                                 capture_output=True, text=True, timeout=1800).stdout
            return int(json.loads(out).get("bytes"))
        if kind == "kopia":
            r = restic_repos(job)[0]
            env = {**_measure_env(r), "KOPIA_CONFIG_PATH": str(kopia_config_path(job, r["repo"])),
                   "KOPIA_PASSWORD": Path(r["password_file"]).read_text().strip(), "KOPIA_CHECK_FOR_UPDATES": "false"}
            out = subprocess.run(["kopia", "content", "stats", "--raw"], capture_output=True, text=True,
                                 timeout=timeout, env=env, stdin=subprocess.DEVNULL).stdout
            m = re.search(r"Total Packed:\s*(\d+)", out) or re.search(r"Total Bytes:\s*(\d+)", out)
            return int(m.group(1)) if m else None
    except Exception:
        return None
    return None


def record_repo_size(state: dict, key: str, size: int) -> None:
    sizes = state.setdefault("repo_sizes", {})
    e = sizes.setdefault(key, {"history": []})
    e["bytes"], e["time"] = size, time.time()
    e["history"] = [h for h in e["history"] if time.time() - h[0] < 90 * 86400] + [[time.time(), size]]


# --- daily alerts / weekly digest (user timer) ---
HEALTH_UNIT = "backupmanager-health"


def install_health_timer(state: dict) -> tuple[bool, str]:
    cfg = notify_cfg(state)
    ok, err = install_job_script_copy()
    if not ok:
        return False, err
    py = app_python()
    SYSTEMD_USER_DIR.mkdir(parents=True, exist_ok=True)
    put_file(SYSTEMD_USER_DIR / f"{HEALTH_UNIT}.service",
        f"[Unit]\nDescription=backupmanager: overdue-backup alerts and weekly digest\n\n"
        f"[Service]\nType=oneshot\nTimeoutStartSec=2h\nExecStart={py} {CFGBAK_JOB_BIN} --health-alerts\n", None)
    timer = SYSTEMD_USER_DIR / f"{HEALTH_UNIT}.timer"
    if cfg.get("stale_alerts") or cfg.get("digest") or cfg.get("monthly") or cfg.get("prometheus") or \
            any((state.get("dest_limits") or {}).values()) or \
            any(isinstance(j, dict) and j.get("trigger") == "realtime" and not j.get("paused") and adv_value(j, "remind_days")
                for j in state.get("syncs") or []):      # (the reminders of a real-time sync that waits for you come from this check)
        put_file(timer, "[Unit]\nDescription=Daily backupmanager health check\n\n[Timer]\nOnCalendar=*-*-* 09:07:00\n"
                         "Persistent=true\n\n[Install]\nWantedBy=timers.target\n", None)
        run_systemctl_user("daemon-reload")
        ok, out = run_systemctl_user("enable", "--now", f"{HEALTH_UNIT}.timer")
        return ok, "Daily health check at 09:07." if ok else out
    run_systemctl_user("disable", "--now", f"{HEALTH_UNIT}.timer")
    timer.unlink(missing_ok=True)
    run_systemctl_user("daemon-reload")
    return True, "Health alerts and digest are off."


