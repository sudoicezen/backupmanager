# --- 📥 BACKREST IMPORTER (an add-on: the backrestimport module): reading Backrest's config.json, finding its container,
#     mapping its paths, probing the repositories. Plans already imported run without it (lib/10_backrest.py). ---


def find_backrest_containers() -> tuple[list[dict], str]:
    """Containers whose image or name says backrest, with their mounts and environment."""
    cli = _container_cli()
    if not cli:
        return [], "Docker / Podman isn't installed or can't be used (are you in the docker group? sudo is tried too)."
    rc, out = _run_quiet(cli + ["ps", "-a", "--format", "{{.ID}}\t{{.Names}}\t{{.Image}}\t{{.Status}}"], timeout=30)
    if rc != 0:
        return [], out.strip()
    found, silent = [], ""
    for line in out.splitlines():
        f = line.split("\t")
        if len(f) >= 3 and ("backrest" in f[2].lower() or "backrest" in f[1].lower()):
            rc2, js = _run_quiet(cli + ["inspect", f[0]], timeout=30)
            try:
                info = json.loads(js)[0]
            except (ValueError, IndexError):
                silent = f"Couldn't ask {cli[-1]} about the container {f[1]}: {js.strip()[-200:] or 'no answer'}"
                continue
            mounts = [{"host": m.get("Source", ""), "container": m.get("Destination", ""), "rw": bool(m.get("RW", True))}
                      for m in info.get("Mounts", []) if m.get("Source") and m.get("Destination")]
            env = dict(e.split("=", 1) for e in (info.get("Config") or {}).get("Env") or [] if "=" in e)
            found.append({"id": f[0], "name": f[1], "image": f[2], "status": f[3] if len(f) > 3 else "",
                          "running": len(f) > 3 and f[3].startswith("Up"),
                          "mounts": mounts, "env": env, "cli": cli})
    return found, "" if found else silent


def backrest_retention(plan: dict) -> dict:
    """Backrest retention (new 'policyTimeBucketed' / 'policyKeepLastN' / 'policyKeepAll' or old flat keys)
    → restic forget flags as a dict."""
    r = plan.get("retention") or {}
    if not isinstance(r, dict):
        return {}                     # (unreadable: keep everything — never thin by a guess)
    out: dict = {}
    tb = r.get("policyTimeBucketed")
    tb = tb if isinstance(tb, dict) or tb is None else {}
    if tb is not None:
        for k in ("hourly", "daily", "weekly", "monthly", "yearly"):
            if _int_or(tb.get(k)):
                out[f"keep-{k}"] = _int_or(tb[k])
        if _int_or(tb.get("keepLastN")):
            out["keep-last"] = _int_or(tb["keepLastN"])
    elif r.get("policyKeepLastN") is not None:
        out["keep-last"] = _int_or(r["policyKeepLastN"])
    elif r.get("policyKeepAll"):
        out = {}
    else:
        for old, new in (("keepLastN", "keep-last"), ("keepHourly", "keep-hourly"), ("keepDaily", "keep-daily"),
                         ("keepWeekly", "keep-weekly"), ("keepMonthly", "keep-monthly"), ("keepYearly", "keep-yearly")):
            if _int_or(r.get(old)):
                out[new] = _int_or(r[old])
    return out


def schedule_hours(cal: str) -> int | None:
    """About how many hours apart a plan's OnCalendar runs — the shapes the importer makes. None: can't tell."""
    if cal in ("daily",):
        return 24
    if cal == "monthly":
        return 720
    if cal == "weekly":
        return 168
    m = re.fullmatch(r"\*-\*-01/(\d+) 02:00:00", cal or "")
    if m:
        return 24 * int(m.group(1))
    m = re.fullmatch(r"\*-\*-(\d\d(?:,\d\d)+) 02:00:00", cal or "")
    if m:       # (the days written out: how far apart they are on average)
        return 730 // len(m.group(1).split(","))
    m = re.fullmatch(r"\*-\*-\* 00/(\d+):00:00", cal or "")
    return int(m.group(1)) if m else None


def backrest_schedule(plan: dict) -> tuple[str, str]:
    """(OnCalendar or '' for manual, note). A schedule systemd wouldn't take becomes daily, with a note — never a
    broken timer (running more often: the plan view raises 'keep the last N' to cover the same time)."""
    sch = plan.get("schedule") or {}
    if not isinstance(sch, dict):
        return "daily", "its schedule couldn't be read — daily"
    if sch.get("disabled"):
        return "", "disabled in Backrest — manual only"
    utc = sch.get("clock") == "CLOCK_UTC"
    cal, note = "daily", "no schedule found — daily"
    if sch.get("cron"):
        c = cron_to_oncalendar(str(sch["cron"]))
        cal, note = (c, f"cron '{sch['cron']}'") if c else \
            ("daily", f"cron '{sch['cron']}' couldn't be converted — daily (change it on the plan if needed)")
        if c and utc:      # (Backrest read that cron in UTC: the same moment here)
            cal, note = c + " UTC", note + " (UTC, as in Backrest)"
    elif _int_or(sch.get("maxFrequencyDays")) > 0:
        n = _int_or(sch.get("maxFrequencyDays"))
        if n == 1:
            cal, note = "daily", "every day"
        elif n < 28:
            cal, note = oncal_days_out(f"*-*-01/{n} 02:00:00"), f"every {n} days (counted from each month's 1st)"
        elif n <= 31:      # ("1/30" is the 31st AND the 1st: twice in a row, then nothing for a month)
            cal, note = "monthly", f"every {n} days in Backrest — monthly here"
        else:
            cal, note = "monthly", f"every {n} days in Backrest — monthly here (more often: keeps more, never less)"
    elif _int_or(sch.get("maxFrequencyHours")) > 0:
        n = _int_or(sch.get("maxFrequencyHours"))
        if n <= 23 and 24 % n == 0:
            cal, note = f"*-*-* 00/{n}:00:00", f"every {n} hour(s)"
        elif n <= 23:      # ("00/18" is 00:00 and 18:00: twice a day, 6 hours apart — the nearest even step more often)
            d = max(x for x in (1, 2, 3, 4, 6, 8, 12) if x <= n)
            cal, note = (f"*-*-* 00/{d}:00:00", f"every {n} hours in Backrest — every {d} hours here (more often: "
                         f"keeps more, never less; a 'keep the last …' rule then reaches back less far)")
        elif n % 24 == 0 and n // 24 < 28:
            d = n // 24
            cal, note = ("daily" if d == 1 else oncal_days_out(f"*-*-01/{d} 02:00:00")), f"every {n} hours (every {d} day(s))"
        else:
            cal, note = "daily", f"every {n} hours in Backrest — daily here (more often: keeps more, never less)"
    elif sch.get("clock") == "CLOCK_LAST_RUN_TIME":
        note = "counted from its last run in Backrest — daily here"
    if oncalendar_ok(cal) is False:
        return "daily", f"{note} — systemd doesn't take '{cal}', so daily"
    return cal, note


def load_backrest_config(text: str) -> tuple[dict, str]:
    try:
        cfg = json.loads(text)
    except ValueError as e:
        return {}, f"Not valid JSON: {e}"
    if not isinstance(cfg, dict) or "repos" not in cfg:
        return {}, "That isn't a Backrest config.json (no 'repos')."
    return cfg, ""


def backrest_plan_view(cfg: dict, plan: dict, mounts: list[dict], container_env: dict) -> dict:
    """Everything needed to migrate one plan, with problems listed."""
    repo = next((r for r in cfg.get("repos", []) if r.get("id") == plan.get("repo")), {}) or {}
    problems: list[str] = []
    env = dict(e.split("=", 1) for e in (repo.get("env") or []) if isinstance(e, str) and "=" in e)
    password = repo.get("password", "") or env.pop("RESTIC_PASSWORD", "")
    # (Backrest fills ${NAME} in from its own environment: the real password isn't here — a field asks for it)
    pw_elsewhere = "${" in str(password)
    if pw_elsewhere:
        password = ""
        env.pop("RESTIC_PASSWORD_FILE", None)
        env.pop("RESTIC_PASSWORD_COMMAND", None)
    pass_file_host = ""
    if not password and env.get("RESTIC_PASSWORD_FILE"):
        pass_file_host = (map_to_host(env.pop("RESTIC_PASSWORD_FILE"), mounts) if mounts else
                          env.pop("RESTIC_PASSWORD_FILE")) or ""
        if not pass_file_host:
            problems.append("The repository password file isn't on a mapped folder.")
    if pw_elsewhere:
        problems.append("Backrest fills this repository's password in from its own environment (${…}) — enter the real "
                        "one by hand, below.")
    elif not password and not pass_file_host:
        if env.get("RESTIC_PASSWORD_COMMAND"):
            problems.append("The password comes from RESTIC_PASSWORD_COMMAND — enter it by hand.")
        else:
            problems.append("No repository password found in the config — enter it by hand.")
    for k in ("RESTIC_PASSWORD_COMMAND", "RESTIC_REPOSITORY", "RESTIC_REPOSITORY_FILE"):
        env.pop(k, None)
    uri = repo.get("uri", "")
    # Backrest fills ${NAME} / ${file:…} in from its own environment when it runs — read here, it's just that text
    if any("${" in str(x) for x in [uri, *env.values(), *(repo.get("flags") or [])]):
        problems.append("Backrest fills some of this repository's settings in from its own environment (${…}) — "
                        "make a copy of config.json with the real address / values in it and import that copy "
                        "(✍️ Backrest config & mappings).")
    repo_forget = repo.get("forgetPolicy") or repo.get("forget_policy") or {}
    fsch = repo_forget.get("schedule") if isinstance(repo_forget, dict) else None
    # (on in Backrest only with a real schedule — cron or a frequency; {} or a clock alone is off, as in Backrest)
    repo_rule = isinstance(fsch, dict) and not fsch.get("disabled") and \
        any(fsch.get(k) for k in ("cron", "maxFrequencyDays", "maxFrequencyHours")) and \
        isinstance(repo_forget.get("retention"), dict)
    if repo_rule:
        # (Backrest: a repository's own rule overrides the plans' — the plan's retention was never used there)
        problems.append("Backrest kept this repository's snapshots by the REPOSITORY's rule, not the plan's — that "
                        "rule is used here. If Backrest keeps running, turn its repository rule off: it thins every "
                        "plan's snapshots there, the migrated one's too.")
    elif repo_forget:
        problems.append("Backrest has a repository-wide thinning rule here — turn it off if Backrest keeps running, or "
                        "it removes snapshots the migrated plan keeps.")
    if str(repo.get("engine") or "").upper() == "RUSTIC":
        problems.append("Backrest runs this repository with rustic, not restic — check a restic run works on it.")
    # local repositories inside the container → host path
    if uri.startswith("/") and mounts:
        hp = map_to_host(uri, mounts)
        if hp:
            uri = hp
        else:
            problems.append(f"The repository {uri} is inside the container, not on a mapped folder.")
    elif uri.startswith("local:/") and mounts:
        hp = map_to_host(uri[6:], mounts)
        uri = hp or uri
    rclone_conf = ""
    if uri.startswith("rclone:"):
        rc_path = env.pop("RCLONE_CONFIG", "") or container_env.get("RCLONE_CONFIG", "")
        candidates = ([rc_path] if rc_path else []) + ["/root/.config/rclone/rclone.conf", "/config/rclone/rclone.conf",
                                                       "/config/rclone.conf"]
        for c in candidates:
            hp = map_to_host(c, mounts) if mounts else c
            if hp and (os.path.exists(hp) or _run_quiet(["sudo", "-n", "test", "-f", hp], timeout=10)[0] == 0):
                rclone_conf = hp
                break
        if not rclone_conf:
            user_conf = str(rclone_config_path())
            rclone_conf = user_conf
            problems.append(f"Backrest's rclone.conf wasn't found on a mapped folder — using yours ({user_conf}); "
                            f"it needs the remote '{uri.split(':')[1]}:'.")
    # Backrest accepts relative paths ("dockhand/"); its container runs from /, and restic stores them
    # as absolute paths (/dockhand), so that's what the snapshots contain.
    raw_paths = plan.get("paths") or []
    if isinstance(raw_paths, str):          # (one path written as text, not a list)
        raw_paths = [raw_paths]
    paths = [br_rel_abs(x).rstrip("/") or "/" if not x.startswith("/") else (x.rstrip("/") or "/")
             for x in raw_paths if isinstance(x, str) and x]
    if not paths:
        problems.append("This plan names no folders (a Docker-volume plan?) — refused: there's nothing to back up. "
                        "Make a plan with its folders here instead.")
    webhook = ""
    other_hooks = extra_discord = 0
    for hk in plan.get("hooks") or []:
        d = (hk.get("actionDiscord") or {}) if isinstance(hk, dict) else {}
        if d.get("webhookUrl") and not webhook:
            webhook = d["webhookUrl"]
        elif d.get("webhookUrl"):
            extra_discord += 1
        elif not d:
            other_hooks += 1
    if other_hooks:
        problems.append(f"{other_hooks} non-Discord hook(s) (commands, Slack, …) aren't migrated.")
    if extra_discord:
        problems.append(f"{extra_discord} more Discord hook(s) — only the first is used (add others under 🔔 Alerts).")
    if repo.get("hooks"):
        problems.append("The repository's own hooks (Backrest › repository › hooks) aren't migrated.")
    for k, what in (("skipIfUnchanged", "skip a backup when nothing changed"),
                    ("commandPrefix", "run restic with nice / ionice (backupmanager runs it gently anyway)")):
        if plan.get(k) or repo.get(k):
            problems.append(f"Backrest's '{k}' ({what}) isn't migrated.")
    maps: list[dict] = []
    if mounts:
        for c in paths:
            pre = c.rstrip("/") + "/"                      # ("/" itself: every mount is inside it)
            # mounts inside the plan path, each its own place; the plan path itself (when it's inside a mount)
            # through the LONGEST mount holding it — two nested mounts (/userdata and /userdata/photos) gave the
            # outer one's (empty) mountpoint folder before (review of 2026-12-15)
            inside = [m for m in mounts if (m["container"].rstrip("/") or "/") == c or
                      (m["container"].rstrip("/") or "/").startswith(pre)]
            host = map_to_host(c, mounts)
            if not inside and host is None:
                problems.append(f"{c} isn't on any folder mapped into the container.")
            for m in inside:
                maps.append({"host": m["host"], "snap": m["container"].rstrip("/") or "/"})
            if host is not None and not any(m["snap"] == c for m in maps):
                maps.append({"host": host, "snap": c})
    maps = list({m["snap"]: m for m in maps}.values())
    for m in maps:
        guard = path_guard(m["snap"])
        if guard and "contains your home" not in guard and m["snap"] not in ("/mnt", "/srv", "/media", "/opt"):
            problems.append(f"{m['snap']} would be mounted over a system folder ({guard}) — refused.")
    cal, note = backrest_schedule(plan)
    retention = backrest_retention({"retention": repo_forget["retention"]} if repo_rule else plan)
    # (it runs here more often than in Backrest — a schedule systemd wouldn't take: "keep the last N" would then cover
    # less time. N is raised to cover at least the same time; keeping more is always safe)
    sch = plan.get("schedule") if isinstance(plan.get("schedule"), dict) else {}
    was_h = (_int_or(sch.get("maxFrequencyHours")) or 24 * _int_or(sch.get("maxFrequencyDays"))) or None
    now_h = schedule_hours(cal)
    if retention.get("keep-last") and was_h and now_h and now_h < was_h:
        n = retention["keep-last"]
        retention["keep-last"] = -(-n * was_h // now_h)
        problems.append(f"It runs more often here than in Backrest ({note}), so 'keep the last {n}' becomes 'keep the "
                        f"last {retention['keep-last']}' — the same stretch of time is kept.")
    elif retention.get("keep-last") and sch.get("cron") and cal == "daily" and "couldn't be converted" in note:
        problems.append(f"Its schedule runs daily here ({note}) — 'keep the last {retention['keep-last']}' now covers "
                        "that many days: raise it on the plan if Backrest ran it less often.")
    prune = repo.get("prunePolicy") or {}
    chk = repo.get("checkPolicy") or {}
    chk_sched = backrest_schedule({"schedule": chk.get("schedule") or {"disabled": True}})[0] if chk else ""
    flags = [str(x) for x in (plan.get("backup_flags") or plan.get("backupFlags") or []) if x is not None]
    # (Backrest always leaves cache folders (CACHEDIR.TAG) out — so does the migrated plan)
    if "--exclude-caches" not in flags:
        flags = ["--exclude-caches"] + flags
    try:
        pct = float(chk.get("readDataSubsetPercent") or 0)
    except (TypeError, ValueError):
        pct = 0
    pct = max(1, round(pct)) if pct > 0 else 0       # (0.5% → 1%: a little more read, never none)
    return {
        "plan_id": plan.get("id", ""), "repo_id": repo.get("id", ""), "uri": uri, "env": env,
        "password": password, "pass_file_host": pass_file_host, "rclone_conf": rclone_conf, "paths": paths,
        "maps": maps, "excludes": list(plan.get("excludes") or []), "iexcludes": list(plan.get("iexcludes") or []),
        "flags": flags, "repo_flags": list(repo.get("flags") or []), "schedule": cal, "schedule_note": note,
        "retention": retention,
        "instance": cfg.get("instance", ""),
        "max_unused": prune.get("maxUnusedPercent", 10) or 10, "problems": problems, "webhook": webhook,
        "check": {"enabled": bool(chk_sched), "schedule": chk_sched or CHECK_DEFAULT_SCHEDULE,
                  "percent": pct},
    }


def br_probe(view: dict, password: str) -> dict:
    """Find Backrest's latest snapshot of this plan (as root, the way the job will run)."""
    # (the same refusals as when the plan is saved, before root starts anything with these settings)
    rcf = view.get("rclone_conf", "")
    data = read_bytes_maybe_root(rcf) if rcf and not root_may_read(rcf) else None
    bad = br_flags_problem([view]) or root_address_problem(view["uri"]) or (
        root_conf_problem(data, str((view.get("env") or {}).get("RCLONE_CONFIG_PASS", ""))) if data else None)
    if bad:
        return {"error": f"not checked: {bad}"}
    with tempfile.TemporaryDirectory(prefix="bm-br-") as td:
        pf = Path(td) / "pw"
        fd = os.open(pf, os.O_WRONLY | os.O_CREAT, 0o600)
        with os.fdopen(fd, "w") as fh:
            fh.write(password)
        os.chmod(td, 0o711)   # root reads the password file; nobody else can list the folder
        env = {"RESTIC_PASSWORD_FILE": str(pf), "RESTIC_REPOSITORY": view["uri"], "RESTIC_CACHE_DIR": BR_CACHE_DIR,
               **view.get("env", {})}
        tmp_conf = None
        if rcf and not root_may_read(rcf):   # root uses a copy of its own, never a file your user can change
            tmp_conf = BR_SECRET_DIR / f".probe-{os.getpid()}.rclone.conf"
            if data is None:   # (never an empty config: the probe would say "no such remote" for the wrong reason)
                return {"error": f"couldn't read {rcf} (root's copy of it can't be made)"}
            subprocess.run(["sudo", "-n", "install", "-d", "-m", "700", str(BR_SECRET_DIR)], capture_output=True)
            _sudo_install_bytes(data, tmp_conf, 0o600)
            rcf = str(tmp_conf)
        if rcf:
            env["RCLONE_CONFIG"] = rcf
        try:
            rc, out = restic_env_run(env, ["snapshots", "--json",
                                           # (this installation's own: another computer's Backrest can share the
                                           # repository — its newest snapshot must never become this job's identity)
                                           "--tag", f"plan:{view['plan_id']}" + (
                                               f",created-by:{view['instance']}" if view.get("instance") else "")],
                                 sudo=True, flags=br_split_flags(view.get("repo_flags")))
            snaps = None
            if rc == 0:
                try:
                    snaps = json.loads(out[out.index("["):]) if "[" in out else []
                except ValueError:
                    snaps = []
            if snaps == [] and view.get("instance"):
                # (an older Backrest didn't tag created-by: its snapshots — and only ones with no installation tag at
                # all; asked while the temporary rclone settings are still there)
                rc, out = restic_env_run(env, ["snapshots", "--json",
                                               "--tag", f"plan:{view['plan_id']}"], sudo=True,
                                         flags=br_split_flags(view.get("repo_flags")))
                if rc == 0:
                    try:
                        snaps = [x for x in (json.loads(out[out.index("["):]) if "[" in out else [])
                                 if not any(str(t).startswith("created-by:") for t in x.get("tags") or [])]
                    except ValueError:
                        snaps = []
        finally:
            if tmp_conf:
                subprocess.run(["sudo", "-n", "rm", "-f", str(tmp_conf)], capture_output=True)
        if rc != 0:
            msg = out.strip().splitlines()[-1] if out.strip() else f"restic exited {rc}"
            return {"error": "wrong password" if "wrong password" in out.lower() else msg[:300]}
        if not snaps:
            return {"snap": None, "count": 0}
        snaps.sort(key=lambda x: x.get("time", ""))
        last = snaps[-1]
        return {"snap": last, "count": len(snaps)}


# ── 🔄 Convert an imported plan into a normal job that runs as you (owner, 2026-12-14: check first) ─────────────────
# Same repositories, passwords, host name and tags, so its history goes on and nothing is uploaded again. Refused —
# with the reason — when the plan would lose something on the way: 📸 (a job running as you can't take a ZFS
# snapshot), settings a normal job doesn't carry, destinations backing up different folders, a remote only Backrest's
# rclone config knows. The plan itself is switched off, not removed: turning it back on undoes the convert.

def br_convert_main(job: dict) -> dict:
    """The destination the job's folders and excludes come from: the first one switched on."""
    return next((d for d in br_dests(job) if not d.get("disabled")), job)


def br_convert_sources(job: dict) -> list[str]:
    """The real folders the converted job backs up (every destination backs up the same ones — else it's refused)."""
    return list(br_reads(br_convert_main(job))[0])


def br_convert_excludes(d: dict) -> list[str]:
    """A destination's excludes, as they read on the real folders (a container path → the real one)."""
    out, (given, _inside, links) = [], br_reads(d)
    for e in d.get("excludes") or []:
        out += br_only_inside(br_follow(br_real_path(e if e.startswith("/") else br_rel_abs(e), d.get("maps") or []) or e, links), list(given))
    return list(dict.fromkeys(out))


def br_convert_blockers(job: dict, state: dict) -> list[str]:
    """Why this plan can't become a normal job as it is — each with what to do (empty = it can)."""
    out: list[str] = []
    dests = br_dests(job)
    if job.get("snap_view"):
        out.append("📸 It backs up from a ZFS snapshot (every file from one moment). A job that runs as you can't take "
                   "or open one, so it would back up the live files instead. Keep it as a plan (add folders with ✏️ "
                   "Edit › ➕), or switch 📸 off first if one moment doesn't matter for these folders.")
    for d in dests:
        if d.get("iexcludes"):
            out.append(f"{d['plan_id']}: case-insensitive excludes ({', '.join(d['iexcludes'][:3])}) - a normal job "
                       "doesn't have them yet. Turn them into normal excludes in ✏️ Edit first.")
        # (--exclude-caches: every import gets it, and a normal job always has it itself)
        own = [x for x in br_split_flags(d.get("flags")) + br_split_flags(d.get("repo_flags")) if x != "--exclude-caches"]
        if own:
            out.append(f"{d['plan_id']}: Backrest's own restic options ({' '.join(own)[:80]}) - a "
                       "normal job doesn't carry them. Keep it as a plan.")
        uri = str(d.get("uri") or "")
        if uri.startswith("rclone:") and shutil.which("rclone"):
            remote = uri.split(":", 2)[1] + ":"
            rc, out_r = _run_quiet(["rclone", "listremotes"], timeout=20)
            if rc == 0 and remote not in out_r.split():
                out.append(f"{d['plan_id']}: the rclone remote {remote} is in Backrest's rclone config, not yours. Add "
                           f"it to yours (☁️ Remotes, or rclone config) with the same settings, then convert.")
    excl = {tuple(sorted(br_convert_excludes(d))) for d in dests if not d.get("disabled")}
    if len(excl) > 1:
        out.append("Its destinations leave out different things (merged plans with their own excludes). A normal job "
                   "has one list for every destination: make them the same in ✏️ Edit, or ✂️ split first.")
    paths = {tuple(sorted(br_live_paths(d))) for d in dests if not d.get("disabled")}
    if len(paths) > 1:
        out.append("Its destinations back up different folders (merged plans). A normal job backs up one set of "
                   "folders to every destination: ✂️ split the plan first, then convert each.")
    shares = [x for x in br_reads(br_convert_main(job))[1]
              if os.path.ismount(x) and _run_quiet(["findmnt", "-n", "-o", "FSTYPE", "-M", x], timeout=10)[1].strip() in NETWORK_FS]
    if shares:
        out.append(f"A network share is mounted inside one of its folders ({', '.join(shares)[:120]}): the plan backs it up, a "
                   "normal job leaves out network shares inside a folder. Keep it as a plan.")
    if not br_convert_sources(job):
        out.append("It has no folders on this computer to back up.")
    return out


def br_convert_job(job: dict, state: dict, extra_excludes: list[str] | None = None) -> dict:
    """The normal restic job this plan becomes (passwords and logins are filled in by the app: they're root's). extra_excludes: real
    files and folders to leave out, not patterns."""
    names = {j["name"] for j in state.get("restic_jobs", [])}
    name, i = job["name"], 2
    while name in names:
        name, i = f"{job['name']}-{i}", i + 1
    dests = br_dests(job)

    def repo(d: dict) -> dict:
        r = d.get("retention") or {}
        keep = {"keep_daily": int(r.get("keep-daily", 0)), "keep_weekly": int(r.get("keep-weekly", 0)),
                "keep_monthly": int(r.get("keep-monthly", 0)), "keep_yearly": int(r.get("keep-yearly", 0)),
                "keep_hourly": int(r.get("keep-hourly", 0)), "keep_last": int(r.get("keep-last", 0))}
        if not any(keep.values()):
            keep["keep_last"] = -1          # (the plan kept everything: so does the job — never "keep none")
        return {"repo": d["uri"], "import_existing": True, "tag": br_forget_tag(d) if d.get("tags") else name,
                "host": d.get("host") or "", "disabled": bool(d.get("disabled")), **keep}
    main = repo(dests[0])
    excl = list(dict.fromkeys(br_convert_excludes(br_convert_main(job)) + [path_as_exclude("restic", p) for p in extra_excludes or []]))
    out = {"name": name, "sources": br_convert_sources(job), "excludes": "\n".join(excl) if len(excl) != 1 or "," not in excl[0] else excl_text(excl),
           "schedule": job.get("schedule") or "manual", "timer_enabled": bool(job.get("timer_enabled", True) or job.get("converting")),      # (converting: off because the last try was cut off)
           "converted_from": job.get("plan_id") or job["name"], "created": time.time(), **main,
           "extra_repos": [repo(d) for d in dests[1:]]}
    out["source"] = out["sources"][0]
    for k in ("alert", "alert_extras", "alert_repeat", "pre_steps", "pre_strict", "limits", "away_days"):
        if k in job:
            out[k] = json.loads(json.dumps(job[k]))
    return out


def br_convert_secret_bytes(d: dict) -> tuple[bytes | None, bytes]:
    """(the password, the login settings) root keeps for a destination — read through sudo (they're root's); the
    password None when it can't be read."""
    secret = BR_SECRET_DIR / d["name"]
    try:
        r = subprocess.run(["sudo", "-n", "cat", str(secret) + ".pass"], capture_output=True, timeout=15)
        r2 = subprocess.run(["sudo", "-n", "cat", str(secret) + ".env"], capture_output=True, timeout=15)
    except (OSError, subprocess.TimeoutExpired):
        return None, b""
    pw = r.stdout if r.returncode == 0 and r.stdout.strip() else None   # (an empty one: refused, never a job without)
    return pw, (r2.stdout if r2.returncode == 0 else b"")


def br_convert_probe(repo: str, pass_file: str, env_file: str, host: str, tag: str) -> tuple[bool, str, list[str]]:
    """As you: does this destination open with the plan's password and settings? → (ok, why not, the folders its
    newest snapshot holds)."""
    env = dict(os.environ)
    try:
        for line in Path(env_file).read_text().splitlines() if env_file else []:
            if "=" in line and not line.lstrip().startswith("#"):
                k, v = line.split("=", 1)
                k = k.strip().removeprefix("export ").strip()
                env[k] = shlex.split(v)[0] if v.strip() else ""
    except (OSError, ValueError):
        pass
    env.update(RESTIC_REPOSITORY=repo, RESTIC_PASSWORD_FILE=pass_file)
    bad = restic_repo_not_yours(repo)
    if bad:
        return False, bad, []
    cmd = ["restic", "snapshots", "--no-lock", "--json"] + (["--host", host] if host else []) + \
          (["--tag", tag] if tag else [])
    try:
        r = subprocess.run(cmd, env=env, capture_output=True, text=True, timeout=300, stdin=subprocess.DEVNULL)
    except (OSError, subprocess.TimeoutExpired) as e:
        return False, str(e), []
    if r.returncode != 0:
        return False, (r.stderr.strip().splitlines() or ["it didn't open"])[-1][:200], []
    if restic_not_read(r.stderr):
        return False, f"you can't read all of its backups: {restic_not_read(r.stderr)}", []
    try:
        snaps = sorted(json.loads(r.stdout or "[]") or [], key=lambda s: s.get("time", ""))
    except ValueError:
        snaps = []
    return True, "", list((snaps[-1].get("paths") or []) if snaps else [])
