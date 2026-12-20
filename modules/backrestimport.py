"""backupmanager module: backrestimport — the Backrest importer (move Backrest plans here; plans already imported run without it)

BUILT by tools/build.py from the src/ pieces listed under "@module backrestimport" in src/PARTS: edit those,
not this file. It runs inside backupmanager.py's own namespace, after its SHA-256 matched the one
that version of backupmanager.py expects; its page methods are added to BackupManagerApp."""
MODULE_KIND = "namespace"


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
class _ModuleAppMethods:     # (methods of BackupManagerApp — copied onto it when the module loads)
    # ----- 📥 Backrest importer (the backrestimport add-on): find, read, map and import plans -----
    def _br_import(self) -> None:
        if not self.require_dep_ids(["restic", "sudo"], "Backrest migration") or not self._prime_sudo():
            return
        self.set_status("🔍 Looking for a Backrest container…")

        def work_() -> None:
            found, err = find_backrest_containers()
            self.call_from_thread(self._br_pick_source, found, err)

        self.run_worker(work_, thread=True, group="backrest")

    def _br_pick_source(self, found: list[dict], err: str) -> None:
        opts = [(f"🐳 {c['name']} ({c['image']}, {c['status']})", str(i)) for i, c in enumerate(found)]
        opts.append(("✍️ Enter the config.json path and folder mappings myself", "manual"))
        fields = [{"kind": "note", "value": (f"Found {len(found)} Backrest container(s)." if found else
                                             f"No Backrest container found{': ' + err if err else ''}.")},
                  {"kind": "select", "id": "src", "label": "Import from:", "options": opts, "value": opts[0][1]}]

        def go(v: dict | None) -> None:
            if not v:
                return
            if v["src"] == "manual":
                self._br_manual()
                return
            c = found[int(v["src"])]
            cpath = c["env"].get("BACKREST_CONFIG", "/config/config.json")
            host_cfg = map_to_host(cpath, c["mounts"])
            if not host_cfg:
                self._show_text("Config not on a mapped folder", f"Backrest's config ({cpath}) isn't on a folder mapped "
                                "into the container, so it can't be read from here. Use the manual option with a "
                                "copy of config.json (docker cp).")
                return
            self._br_load(host_cfg, c["mounts"], c["env"], f"container {c['name']}", c)

        self.push_screen(FormModal("🔍 Backrest → restic", fields, "Next ›", "primary"), go)

    def _br_import_file(self) -> None:
        if not self.require_dep_ids(["restic", "sudo"], "Backrest migration") or not self._prime_sudo():
            return
        fields = [
            {"kind": "input", "id": "cfg", "label": "Where is Backrest's config.json? (in Docker it's in the folder "
                                                    "you mapped to /config)",
             "value": str(HOME) + "/", "placeholder": "/path/to/backrest/config/config.json"},
            {"kind": "note", "value": "[dim]If Backrest runs in Docker / Podman, its folder mappings are read from the "
                                      "container automatically; otherwise you'll be asked for them.[/dim]"},
        ]

        def validate(v: dict) -> str | None:
            f = os.path.expanduser(v["cfg"].strip())
            if os.path.isdir(f):
                f = os.path.join(f, "config.json")
            text, err = read_root_file(f)
            if err:
                return err
            _c, err = load_backrest_config(text)
            return err or None

        def go(v: dict | None) -> None:
            if not v:
                return
            f = os.path.expanduser(v["cfg"].strip())
            if os.path.isdir(f):
                f = os.path.join(f, "config.json")
            self.set_status("🔍 Looking for the matching Backrest container…")

            def work_() -> None:
                found, err_ = find_backrest_containers()
                real = os.path.realpath(f)
                # (the container whose mount holds config.json most closely — a running one first: an old stopped
                # Backrest, or one mounting / or a whole home, would bring the wrong mappings)
                match, best = None, None
                for c in found:
                    for m in c["mounts"]:
                        h = os.path.realpath(m["host"])
                        if real == h or real.startswith(h.rstrip("/") + "/"):
                            score = (bool(c.get("running")), len(h))
                            if best is None or score > best:
                                match, best = c, score
                self.call_from_thread(self._br_file_mappings, f, match, err_ if shutil.which("docker") or shutil.which("podman") else "")

            self.run_worker(work_, thread=True, group="backrest")

        self.push_screen(FormModal("📥 Import from Backrest", fields, "Next ›", "primary", validate), go)

    def _br_file_mappings(self, cfg_path: str, container: dict | None, unasked: str = "") -> None:
        if container:
            self.set_status(f"Using the folder mappings of container {container['name']}.")
            self._br_load(cfg_path, container["mounts"], container["env"], f"container {container['name']}", container)
            return
        text, _e = read_root_file(cfg_path)
        cfg, _e = load_backrest_config(text)
        needed: list[str] = []
        for pl in cfg.get("plans") or []:
            if not isinstance(pl, dict):
                continue
            paths = pl.get("paths") or []
            for x in ([paths] if isinstance(paths, str) else paths):   # (one text value: one path, as the lib reads it)
                if not isinstance(x, str) or not x:
                    continue
                x = br_rel_abs(x) if not x.startswith("/") else x
                x = x.rstrip("/") or "/"
                if x not in needed:
                    needed.append(x)
        lines = "\n".join(f"/folder/on/this/computer:{x}" for x in needed)
        fields = [
            *([{"kind": "note", "value": f"⚠️ Couldn't ask Docker / Podman about Backrest's container ({escape_markup(unasked.strip()[-200:])}). Does it "
                                         "run in one? Then close this and try again: its folders are filled in for you."}] if unasked else []),
            {"kind": "note", "value": ("No running Backrest container matches that config, so tell me" if not unasked else "Or tell me") + " which folder on "
                                      "this computer each Backrest path came from — the same lines as the volumes in "
                                      "your docker-compose / docker run (host:container). Replace the left side of "
                                      "each line; one container path can be split into several lines (e.g. "
                                      "/immich/core and /immich/upload)."},
            {"kind": "checkbox", "id": "native", "value": False,
             "label": "Backrest ran directly on this computer (not in a container) — no mappings needed"},
            {"kind": "textarea", "id": "maps", "label": "Mappings (host:container):", "value": lines},
        ]

        def validate(v: dict) -> str | None:
            if v.get("native"):
                return None
            maps, err = parse_mappings(v["maps"])
            if err:
                return err
            for m in maps:
                if m["host"].startswith("/folder/on/this/computer"):
                    return f"Replace /folder/on/this/computer with the real folder for {m['container']}."
                if not os.path.isdir(m["host"]) and _run_quiet(["sudo", "-n", "test", "-d", m["host"]], timeout=10)[0] != 0:
                    return f"{m['host']} doesn't exist on this computer."
            return None

        def go(v: dict | None) -> None:
            if not v:
                return
            maps, _ = parse_mappings("" if v.get("native") else v["maps"])
            self._br_load(cfg_path, maps, {}, "config file", None)

        self.push_screen(FormModal("🗺 Where did Backrest's folders come from?", fields, "Next ›", "primary", validate),
                         go)

    def _br_manual(self) -> None:
        fields = [
            {"kind": "input", "id": "cfg", "label": "Path to Backrest's config.json:",
             "value": str(HOME / ".config/backrest/config.json")},
            {"kind": "textarea", "id": "maps", "value": "",
             "label": "Folder mappings, one per line as host:container (from docker-compose / docker run -v). "
                      "Leave empty if Backrest ran directly on this computer:"},
        ]

        def validate(v: dict) -> str | None:
            _m, err = parse_mappings(v["maps"])
            return err or None

        def go(v: dict | None) -> None:
            if not v:
                return
            mounts, _ = parse_mappings(v["maps"])
            self._br_load(os.path.expanduser(v["cfg"].strip()), mounts, {}, "manual", None)

        self.push_screen(FormModal("✍️ Backrest config & mappings", fields, "Next ›", "primary", validate), go)

    def _br_load(self, cfg_path: str, mounts: list[dict], cenv: dict, label: str, container: dict | None) -> None:
        text, err = read_root_file(cfg_path)
        if err:
            self._show_text("Can't read Backrest's config", err)
            return
        cfg, err = load_backrest_config(text)
        if err:
            self._show_text("Can't read Backrest's config", err)
            return
        plans = [pl for pl in (cfg.get("plans") or []) if isinstance(pl, dict)] if isinstance(cfg.get("plans"), list) else []
        if not plans:
            self._show_text("No plans", "Backrest's config has no backup plans (or none that can be read).")
            return
        if not isinstance(cfg.get("repos"), list):
            cfg["repos"] = []
        cfg["repos"] = [r for r in cfg["repos"] if isinstance(r, dict)]
        views, unreadable = [], []
        for pl in plans:
            try:          # (one odd plan never takes the app down: it's named and left out)
                views.append(backrest_plan_view(cfg, pl, mounts, cenv))
            except Exception as e:  # noqa: BLE001
                unreadable.append(f"{pl.get('id', '?')}: {type(e).__name__}")
        if unreadable:
            self.notify("These plans couldn't be read and are left out: " + "; ".join(unreadable)[:300],
                        severity="warning", timeout=20)
        if not views:
            return
        # (already here: a job of its own — or a plan merged into another job, which runs as one of its destinations)
        done = {j["plan_id"] for j in self._br_jobs()} | \
            {m.get("plan_id") for j in self._br_jobs() for m in j.get("merged_plans") or []}
        fields: list[dict] = [{"kind": "note", "value": f"From {label}: {cfg_path}"
                                                        + (f" · {len(mounts)} folder mapping(s)" if mounts else
                                                           " · no mappings (Backrest ran on this computer)")}]
        need_pw: dict[str, str] = {}
        pw_field: dict[str, str] = {}   # repository id → its field (numbered: an id like "nas.local" can't name one)
        for i, v in enumerate(views):
            ret = ", ".join(f"{k.replace('keep-', '')} {n}" for k, n in v["retention"].items()) or "keep all"
            maps = "; ".join(f"{m['snap']} ← {m['host']}" for m in v["maps"]) if v["maps"] else ", ".join(v["paths"])
            fields.append({"kind": "checkbox", "id": f"p{i}", "value": v["plan_id"] not in done and not any(
                "refused" in x for x in v["problems"]),
                "label": f"Plan '{v['plan_id']}'" + (" (already migrated)" if v["plan_id"] in done else "")
                         + f" — {_no_login(v['uri'])} · {maps} · {v['schedule_note']} · keep {ret}"})
            for pr in v["problems"]:
                fields.append({"kind": "note", "value": f"   [yellow]⚠️ {pr}[/yellow]"})
            if not v["password"] and not v["pass_file_host"] and v["repo_id"] not in need_pw:
                need_pw[v["repo_id"]] = v["uri"]
                pw_field[v["repo_id"]] = f"pw-{len(pw_field)}"
        for rid, uri in need_pw.items():
            fields.append({"kind": "input", "id": pw_field[rid], "password": True,
                           "label": f"Password for repository '{rid}' ({_no_login(uri)}):", "value": ""})
        af = alert_fields(self.state, None, "these plans")
        if any(vw.get("webhook") for vw in views):
            af[0]["options"].insert(0, ("Keep each plan's own Discord webhook from Backrest",
                                        "_own"))
            af[0]["value"] = "_own"
        fields += af + [
            {"kind": "checkbox", "id": "prune", "value": True,
             "label": "Prune once a week (with the first run after 7 days) — frees space after retention, like Backrest's prune schedule"},
            {"kind": "checkbox", "id": "timers", "value": True, "label": "Turn the schedules on now"},
            {"kind": "checkbox", "id": "userconf", "value": True,
             "label": "Use this computer's rclone config (recommended) — Backrest's remotes are copied into yours, so "
                      "the Remotes page manages them; Backrest's file isn't changed"},
        ]
        if container:
            fields.append({"kind": "checkbox", "id": "stop", "value": False,
                           "label": f"Stop the Backrest container '{container['name']}' afterwards — otherwise "
                                    "turn these plans off in Backrest so they don't run twice"})

        def validate(v: dict) -> str | None:
            chosen = [views[i] for i in range(len(views)) if v.get(f"p{i}")]
            if not chosen:
                return "Tick at least one plan."
            for c in chosen:
                if any("refused" in x for x in c["problems"]):
                    return f"Plan '{c['plan_id']}' can't be migrated as is (see the warning)."
                if not c["password"] and not c["pass_file_host"] and not v.get(pw_field.get(c["repo_id"], "")):
                    return f"Enter the password for repository '{c['repo_id']}'."
            return None

        def go(v: dict | None) -> None:
            if not v:
                return
            chosen = [views[i] for i in range(len(views)) if v.get(f"p{i}")]
            for c in chosen:
                if not c["password"] and c["pass_file_host"]:
                    t, e = read_root_file(c["pass_file_host"])
                    c["password"] = t.strip()
                if not c["password"]:
                    c["password"] = v.get(pw_field.get(c["repo_id"], ""), "")
            opts = {"alert": v.get("alert", ""), "alert_extras": bool(v.get("alert_extras", True)), "prune": v.get("prune", True),
                    "timers": v.get("timers", True), "stop": v.get("stop", False),
                    "userconf": v.get("userconf", True),
                    "unticked": [w["plan_id"] for i, w in enumerate(views) if not v.get(f"p{i}") and w["plan_id"] not in done]
                    + [x.rsplit(": ", 1)[0] for x in unreadable]}
            self.set_status(f"🔐 Checking {len(chosen)} repositor{'y' if len(chosen) == 1 else 'ies'} as root…")

            def probe() -> None:
                results = [(c, br_probe(c, c["password"])) for c in chosen]
                self.call_from_thread(self._br_confirm, results, opts, container)

            def start() -> None:
                self.run_worker(probe, thread=True, group="backrest")
            # (yours too when they're to use it. Declined: those plans are listed with why, or keep Backrest's)
            mine = [{**c, "rclone_conf": str(rclone_config_path())} for c in chosen
                    if opts["userconf"] and str(c["uri"]).startswith("rclone:") and not _uses_own_rclone_conf(c)]
            self._root_rclone_first([("backrest", c) for c in chosen + mine], start, start)

        self.push_screen(FormModal("📋 Backrest plans to migrate", fields, "Check Repositories ›", "primary", validate),
                         go)

    def _br_confirm(self, results: list, opts: dict, container: dict | None) -> None:
        lines, ok_plans = [], []
        for view, res in results:
            if res.get("error"):
                lines.append(f"❌ {view['plan_id']}: {res['error']}")
                continue
            snap = res.get("snap")
            if snap:
                host, tags, paths = snap.get("hostname", ""), list(snap.get("tags") or []), snap.get("paths") or []
                # (this installation's tag, always — snapshots of an older Backrest have none: without it, retention
                # would pick by plan and host alone, and another computer's Backrest of the same name shares both)
                if view.get("instance") and not any(str(t).startswith("created-by:") for t in tags):
                    tags.append(f"created-by:{view['instance']}")
                same = sorted(p.rstrip("/") for p in paths) == sorted(view["paths"])
                lines.append(f"✅ {view['plan_id']}: {res['count']} Backrest snapshot(s); continues from "
                             f"{snap.get('short_id', '')} ({snap.get('time', '')[:16].replace('T', ' ')}), host "
                             f"'{host}', tags {', '.join(tags)}")
                if not same:
                    lines.append(f"   ⚠️ Its paths ({', '.join(paths)}) differ from the plan's "
                                 f"({', '.join(view['paths'])}) — the first run reads everything once (still no "
                                 "re-upload).")
            else:
                host = view["instance"] or socket.gethostname()
                tags = [f"plan:{view['plan_id']}"] + ([f"created-by:{view['instance']}"] if view["instance"] else [])
                lines.append(f"🆕 {view['plan_id']}: the repository works but has no snapshots of this plan yet — "
                             f"the first backup is a full one (host '{host}').")
            ok_plans.append((view, host, tags))
        if not ok_plans:
            self._show_text("Nothing can be migrated", "\n".join(lines))
            return
        lines += ["", "Each plan becomes a root backup job (systemd service + timer). Empty mount-point folders are "
                      "created for the container paths."]

        def go(v: dict | None) -> None:
            if v is None or not self._prime_sudo():
                return
            notes = []
            # (a merged plan's too: root's password and address files go by name, and it still reads its own)
            names = {d["name"] for j in self._br_jobs() for d in br_dests(j) if d.get("name")}
            todo = []
            for view, host, tags in ok_plans:
                name = sanitize_slug(view["plan_id"]) or "plan"
                # (the same plan and repository: by address — or by Backrest's repository id, since a remote renamed
                # when your rclone setup was adopted ("NAME-backrest") no longer matches by address)
                same = (lambda d: d.get("plan_id") == view["plan_id"] and (
                    repo_key(d.get("uri", "")) == repo_key(view["uri"]) or
                    bool(d.get("repo_id")) and d.get("repo_id") == view.get("repo_id")))
                # (merged into another job: it already runs there as one of its destinations — importing it again
                # would back it up twice, with two timers fighting over one repository)
                host_job = next((j for j in self._br_jobs() for m in j.get("merged_plans") or [] if same(m)), None)
                if host_job:
                    notes.append(f"↪ {view['plan_id']}: already runs as part of '{host_job['name']}' (merged) — not "
                                 "imported again. To change it, split it off there first.")
                    continue
                old = next((j for j in self._br_jobs() if same(j)), None)
                if old:
                    name = old["name"]
                else:
                    base, i = name, 2
                    while name in names:
                        name, i = f"{base}-{i}", i + 1
                names.add(name)
                job = {k: view[k] for k in ("plan_id", "repo_id", "uri", "env", "rclone_conf", "paths", "maps",
                                            "excludes", "iexcludes", "flags", "repo_flags", "schedule", "retention",
                                            "max_unused", "check")}
                alert = opts["alert"]
                if alert == "_own":
                    own = view.get("webhook", "")
                    alert = next((c for c in discord_channels(self.state) if channel_url(c) == own), "") if own else ""
                    if own and not alert:
                        alert = save_channel(self.state, f"backrest-{view['plan_id']}", own)
                job.update({"name": name, "host": host, "tags": tags, "alert": alert,
                            "alert_extras": opts["alert_extras"],
                            "prune_weekly": opts["prune"], "timer_enabled": opts["timers"]})
                if old:
                    # (imported again: only where the plan's data lives and how to reach it is refreshed — everything
                    # you decide here stays: schedule (a merged one too), retention, timer on/off, alerts, excludes,
                    # check, tags, merged destinations, real folders, pre-backup steps, drill, limits, 📸. A re-import
                    # must never thin more history or stop a running timer.)
                    fresh = {k: job[k] for k in ("uri", "repo_id", "env", "rclone_conf", "paths", "maps", "repo_flags")
                             if k in job}
                    differs = [w for k, w in (("schedule", "schedule"), ("retention", "retention"),
                                              ("excludes", "excludes")) if job.get(k) != old.get(k)]
                    job = {**copy.deepcopy(old), **fresh}
                    if old.get("added_paths"):   # (➕ folders added here: Backrest never knew them)
                        br_set_added(job, old["added_paths"])
                    if differs:
                        notes.append(f"ℹ️ {view['plan_id']}: Backrest's {', '.join(differs)} differ from this job's — "
                                     "kept yours (change them on the plan here if you want Backrest's).")
                todo.append((view, job, old))
            self._br_ask_places([j for _v, j, _o in todo], lambda: install(todo, notes))

        def install(todo: list, notes: list[str]) -> None:
            left = [r[0]["plan_id"] for r in results if r[1].get("error")]   # (chosen, but not running here)
            moved = []
            for view, job, old in todo:
                conf_note = ""
                prev = json.loads(json.dumps(job))
                adopted = False
                if opts.get("userconf", True) and job.get("rclone_conf") and not _uses_own_rclone_conf(job):
                    cok, cmsg = br_adopt_user_conf(job)
                    adopted = cok and _uses_own_rclone_conf(job)
                    conf_note = f" rclone: {cmsg}." if cok else f" ⚠️ kept Backrest's rclone config ({cmsg})."
                # (root's password file is written first of all: a put-back needs the one that opens the old repository)
                old_pw = br_convert_secret_bytes(old)[0] if old else None
                ok, msg = install_br_job(job, view["password"])
                if ok and adopted:
                    tok, tmsg = br_test_repo(job)
                    if tok:
                        conf_note += f" 🧪 {tmsg}."
                    else:
                        job.clear()
                        job.update(prev)
                        ok, msg = install_br_job(job, view["password"])
                        conf_note = (f" ⚠️ your rclone config failed the test, so it uses Backrest's ({tmsg.splitlines()[0]}).")
                msg += conf_note
                if ok and old:            # (replaced only once the new one is in place: a failed install keeps it)
                    self.state["backrest_jobs"] = [job if j is old else j for j in self._br_jobs()]
                elif old:
                    # (root's files may already be the new ones: put the old job's back, so what runs is what's shown)
                    bad = br_put_back(old, password=old_pw.decode() if old_pw else None)
                    msg += f" {bad}" if bad else " The job's previous setup was put back." if old_pw else (
                        " Its previous settings were put back, but root's password file couldn't be read before, so it may hold the new password now. "
                        f"If its runs can't open the repository: the old one is in {BR_SECRET_DIR}/{old['name']}.pass.old-…, put there today.")
                elif ok:
                    self._br_jobs().append(job)
                    if job["check"].get("enabled"):
                        cok, cmsg, _sc = install_check("backrest", job, self.state)
                        msg += f" Repository checks: {cmsg}"
                (moved if ok else left).append(view["plan_id"])
                # (moved now: whether Backrest still runs it is asked anew)
                self.state["br_moved_ok"] = [x for x in self.state.get("br_moved_ok") or [] if x != view["plan_id"]]
                notes.append(("✅ " if ok else "❌ ") + f"{view['plan_id']}: {msg}")
            save_state(self.state)
            if opts.get("stop") and container and left:
                # (a plan that didn't make it here is backed up by Backrest alone)
                notes.append(f"⚠️ Container {container['name']} was left running: {', '.join(left)} "
                             f"{'is' if len(left) == 1 else 'are'} not set up here, so only Backrest backs "
                             f"{'it' if len(left) == 1 else 'them'} up. Turn the plans that did move off in Backrest, or "
                             "they run twice.")
            elif opts.get("stop") and container:
                rc, out = _run_quiet(container["cli"] + ["stop", container["id"]], timeout=120)
                notes.append(f"Stopped container {container['name']}." if rc == 0 else f"⚠️ Couldn't stop it: {out[-200:]}")
                if rc == 0 and opts.get("unticked"):
                    notes.append(f"⚠️ Not moved here (you didn't choose them, or they couldn't be read): "
                                 f"{', '.join(opts['unticked'])} — with the container stopped nothing backs them up.")
            else:
                # (only the plans that moved: one that failed here must keep running in Backrest, or nothing backs it up)
                if moved:
                    notes.append(f"Remember to turn {'this plan' if len(moved) == 1 else 'these plans'} off in Backrest "
                                 f"(or stop its container): {', '.join(moved)}.")
                if left:
                    notes.append(f"⚠️ Leave {'this plan' if len(left) == 1 else 'these plans'} on in Backrest: "
                                 f"{', '.join(left)} — not set up here, so only Backrest backs "
                                 f"{'it' if len(left) == 1 else 'them'} up.")
            if moved:
                notes.append(f"{'It is' if len(moved) == 1 else 'They are'} now listed on Restic: Backups & Schedules "
                             "(marked ⟵ Backrest).")
            self.refresh_backrest_page()
            self._show_text("Backrest → restic", "\n".join(notes))

        self.push_screen(FormModal("✅ Ready to migrate", [{"kind": "text", "value": "\n".join(lines)}],
                                   f"Create {len(ok_plans)} Job(s)", "success"), go)


    # ----- 🔄 convert an imported plan into a normal job that runs as you -----
    def _br_convert(self, job: dict) -> None:
        """Check first: what it would lose (refused, with what to do), what you can't read (listed; excluded if you
        choose), and that every destination opens as you. Then — typed — the job is made and the plan switched off
        (kept: turning it back on undoes it). Same repositories and history; nothing uploaded again."""
        name = job.get("plan_id") or job["name"]
        if job.get("converted_to") and any(j["name"] == job["converted_to"] for j in self.state.get("restic_jobs", [])):
            self._result("🔄 Convert", True, f"'{name}' was converted already: the job '{job['converted_to']}' backs "
                         "it up now. Turn the plan's timer back on (and that job's off) to undo it.")
            return
        blockers = br_convert_blockers(job, self.state)
        if blockers:
            self._show_text(f"🔄 '{name}' stays a plan for now", "It can't become a normal job without losing "
                            "something:\n\n" + "\n\n".join(f"• {b}" for b in blockers) + "\n\nIt keeps running as it "
                            "is. Nothing was changed.")
            return
        if not shutil.which("restic"):
            self._result("🔄 Convert", False, "restic isn't installed for your user.")
            return
        if not self._prime_sudo():   # (its passwords and logins are root's: read once, through sudo)
            return
        self.set_status(f"🔍 Checking '{name}': what you can read, and every destination as you…")

        def work_() -> None:
            draft = br_convert_job(job, self.state)
            res = access_scan([("b", s) for s in draft["sources"]])
            tmp = Path(tempfile.mkdtemp(prefix="bm-convert-"))
            os.chmod(tmp, 0o700)
            probes = []
            try:
                for i, (d, r) in enumerate(zip(br_dests(job), restic_repos(draft))):
                    pw, env = br_convert_secret_bytes(d)
                    if pw is None:
                        probes.append((d, False, "its password couldn't be read (sudo)", []))
                        continue
                    pf, ef = tmp / f"{i}.pass", tmp / f"{i}.env"
                    pf.write_bytes(pw)
                    ef.write_bytes(env)
                    probes.append((d, *br_convert_probe(r["repo"], str(pf), str(ef), r.get("host", ""),
                                                        r.get("tag", ""))))
            finally:
                shutil.rmtree(tmp, ignore_errors=True)
            report = access_report_text("restic", {"name": job.get("plan_id") or job["name"]}, res)   # (reads containers)
            self.call_from_thread(self._br_convert_review, job, draft, res, probes, report)
        self.run_worker(work_, thread=True, group="br-convert", exclusive=True)

    def _br_convert_review(self, job: dict, draft: dict, res: dict, probes: list, report: tuple) -> None:
        name = job.get("plan_id") or job["name"]
        self.set_status("")
        bad = [p for p in probes if not p[1]]
        if bad:
            self._show_text(f"🔄 '{name}' stays a plan for now", "These destinations don't open as you (a job that "
                            "runs as you would fail there):\n\n" + "\n".join(
                                f"• {_no_login(d['uri'])}: {why}" for d, _ok, why, _p in bad) + "\n\nOften: an SSH key only "
                            "root has, or a login file only root can read. Nothing was changed.")
            return
        text, n = report
        if n < 0:
            self._result("🔄 Convert", False, text)
            return
        unreadable = [i["path"] for i in res["items"]] + res["path"]
        same = [set(p) == set(draft["sources"]) for _d, _ok, _w, p in probes if p]
        lines = [f"'{name}' becomes the normal backup job '{draft['name']}', running as you, on its schedule "
                 f"({draft['schedule']}).", "",
                 f"Folders ({len(draft['sources'])}): " + ", ".join(draft["sources"]), "",
                 "Destinations - each opened as you with the plan's own password and settings:"]
        lines += [f"  ✅ {_no_login(d['uri'])}" for d, *_x in probes]
        lines += ["", ("First run: quick - the same folders as the plan's newest snapshots, so only changes are read."
                       if same and all(same) else
                       "First run: reads every file once (the plan saw them at Backrest's container paths; the job "
                       "uses the real ones). Nothing is uploaded again - restic finds the data it already has."),
                  "Old snapshots get the app's tag (restic tag --add backupmanager), so the job's retention keeps "
                  "thinning them as one history, by the plan's own rules."]
        if unreadable:
            lines += ["", f"⚠️ {len(unreadable)} item(s) you can't read (the job would leave them out):"] + \
                     [f"  {p}" for p in unreadable[:15]] + (["  …"] if len(unreadable) > 15 else [])
        lines += ["", "The plan is switched off, not removed: turning its timer back on (and the job's off) undoes "
                      "this. Its root files stay until you remove the plan."]
        fields = [{"kind": "text", "value": "\n".join(lines)}]
        if unreadable:
            fields.append({"kind": "checkbox", "id": "excl", "value": True,
                           "label": f"Leave the {len(unreadable)} unreadable item(s) out (they're excluded), and convert"})

        def go(v: dict | None) -> None:
            if v is None:      # (nothing unreadable: a form without a question answers {} — and the button did nothing)
                return
            if unreadable and not v.get("excl"):
                self._result("🔄 Convert", False, "Not converted: the job would skip those items on every run. Make "
                             "them readable (🔍 shows how) or tick 'leave them out'.")
                return
            self._br_convert_apply(job, br_convert_job(job, self.state, unreadable if unreadable else None))
        self.push_screen(FormModal(f"🔄 Convert '{name}' to a normal job?", fields, "Convert", "warning",
                                   agree=True), go)

    def _br_convert_apply(self, job: dict, draft: dict) -> None:
        if not self._prime_sudo():
            return
        self.set_status(f"🔄 Converting '{job.get('plan_id') or job['name']}'… (tagging old snapshots can take a while)")
        self.run_worker(lambda: self._br_convert_work(job, draft), thread=True, group="br-convert", exclusive=True)

    def _br_convert_work(self, job: dict, draft: dict) -> None:
        """In this order, so nothing runs twice and every step can be undone: the plan off (and not running), your
        copies of its passwords, the old snapshots tagged, the job written. Any step failing puts it all back."""
        run: dict = {"was_on": bool(job.get("timer_enabled", True) or job.get("converting")), "written": [], "made": False, "notes": []}
        try:
            why = self._br_convert_steps(job, draft, run)
        except Exception as e:  # noqa: BLE001 — (a full disk, say: the plan was left switched off, and nothing said so)
            debug_swallowed("_br_convert_work")
            why = "" if run.get("done") else f"It stopped half-way: {e}"      # (done: only a window about it failed)
        if why:
            self._br_convert_undo(job, draft, run, why)

    def _br_convert_undo(self, job: dict, draft: dict, run: dict, why: str) -> None:
        """Everything the convert did, taken back. The plan can't be switched on again (sudo forgot your password meanwhile)? Then
        that's said, and it stays marked as cut off: the Doctor and the overdue alerts know it too."""
        name = job.get("plan_id") or job["name"]
        self.state["restic_jobs"] = [j for j in self.state.get("restic_jobs", []) if j is not draft]
        if run["made"]:
            try:
                remove_restic_job_files(draft["name"])
            except Exception:  # noqa: BLE001 — (the plan must get its timer back whatever this says)
                debug_swallowed("_br_convert_undo")
        for f in run["written"]:
            with contextlib.suppress(OSError):
                f.unlink()
        left = ""
        if run["was_on"] and not job.get("timer_enabled", True):
            job["timer_enabled"] = True
            left = br_put_back(job)
            job["timer_enabled"] = not left
        if not left:
            br_runs_again(job, self.state)
        job.pop("converted_to", None)
        with contextlib.suppress(OSError):
            save_state(self.state)
        notes = "\n" + "\n".join(run["notes"]) if run["notes"] else ""
        if not left:
            self.call_from_thread(self._result, "🔄 Not converted", False, f"{why}\n\nNothing was changed: the plan runs as before.{notes}")
            return

        def again() -> None:
            if not self._prime_sudo():
                return
            job["timer_enabled"] = True
            bad = br_put_back(job)
            job["timer_enabled"] = not bad
            if not bad:
                br_runs_again(job, self.state)
            save_state(self.state)
            self.refresh_all()
            self._result("🔄 Not converted", not bad, bad or f"The plan '{name}' is on again and runs as before.")
        self.call_from_thread(self._menu_fns, f"❌ Not converted: {why}{notes}\n\n⚠️ The plan '{name}' is still switched OFF: nothing backs up its "
                              f"folders now. {left}", [("▶ Switch the plan back on now (sudo may ask for your password)", again),
                                                      ("Later (🩺 Doctor keeps showing it)", lambda: None)])

    def _br_convert_steps(self, job: dict, draft: dict, run: dict) -> str:
        """The convert itself; "" when it went through, else why not (run: what there is to undo)."""
        name, notes, written = job.get("plan_id") or job["name"], run["notes"], run["written"]
        away = br_not_compared(job)      # (the plan's note about it is root's, and its snapshots name the folders another way)
        if away is None:
            return "It couldn't be looked at whether a folder of the plan is away (sudo gave no answer). Try again."
        if away:
            return (f"{', '.join(away)} was away or empty, and no run of the plan has looked since whether files are missing. Is it back? Run "
                    f"the plan once, then convert it. Not coming back? sudo sh -c 'rm {BR_CACHE_DIR}/.hold-since-{br_job_hash(job)}-*'")
        # 1. the plan off first — and not mid-run: restic tag needs the repository to itself
        # (written down first: cut off half-way, the plan was off, the new job not there, and nobody told)
        if run["was_on"]:      # (a plan you had switched off yourself isn't waiting for anything)
            job["converting"] = draft["name"]
            save_state(self.state)
            before = job.get("timer_enabled", True)
            job["timer_enabled"] = False
            okp, msgp = install_br_job(job, None)
            if not okp:
                job["timer_enabled"] = before
                return f"The plan's timer couldn't be switched off ({msgp})."
        rc, out = _run_quiet(["systemctl", "is-active", f"{br_unit_base(job)}.service"], timeout=15)
        if out.strip() in ("active", "activating"):
            return "The plan is running right now. Convert it once it's finished."
        # 2. your own private copies of its passwords and logins
        for i, (d, r) in enumerate(zip(br_dests(job), [draft] + draft["extra_repos"])):
            pw, env = br_convert_secret_bytes(d)
            if pw is None:
                return f"{_no_login(d['uri'])}: its password couldn't be read (or it's empty)."
            RESTIC_SECRETS_DIR.mkdir(mode=0o700, parents=True, exist_ok=True)
            # (never over a file that holds something else: a job split off an earlier convert of this plan may use it)
            stem, n = f"{draft['name']}--{i}", 2
            while any(f.exists() and f.read_bytes() != data for f, data in ((RESTIC_SECRETS_DIR / f"{stem}.pass", pw), (RESTIC_SECRETS_DIR / f"{stem}.env", env))):
                stem, n = f"{draft['name']}--{i}-{n}", n + 1
            pf = RESTIC_SECRETS_DIR / f"{stem}.pass"
            for f, data in ((pf, pw), (RESTIC_SECRETS_DIR / f"{stem}.env", env)):
                if f.suffix == ".env" and not data.strip():
                    continue
                if not f.exists():
                    written.append(f)
                put_file(f, data)
                r["password_file" if f.suffix == ".pass" else "env_file"] = str(f)
        # 3. the old snapshots: the app's tag, so retention thins them with the new ones (one history)
        for r in [draft] + draft["extra_repos"]:
            bad = restic_repo_not_yours(r["repo"])      # (the plan may have run since the check: root wrote the newest one)
            if bad:
                return f"{_no_login(r['repo'])}: {bad}"
            env = dict(os.environ, RESTIC_REPOSITORY=r["repo"], RESTIC_PASSWORD_FILE=r["password_file"])
            if r.get("env_file"):
                env.update(read_env_file(r["env_file"]))
            cmd = ["restic", "tag", "--add", "backupmanager"] + (["--host", r["host"]] if r.get("host") else []) + \
                  (["--tag", r["tag"]] if r.get("tag") else [])
            try:
                res = subprocess.run(cmd, env=env, capture_output=True, text=True, timeout=3600,
                                     stdin=subprocess.DEVNULL)
            except (OSError, subprocess.TimeoutExpired) as e:
                return f"{_no_login(r['repo'])}: tagging the old snapshots didn't finish ({e})."
            if res.returncode != 0:
                return (f"{_no_login(r['repo'])}: tagging the old snapshots failed: "
                            f"{(res.stderr.strip().splitlines() or ['?'])[-1][:200]}")
            if restic_not_read(res.stderr):
                return (f"{_no_login(r['repo'])}: you can't read all of its backups, so the job couldn't clean up there: "
                        f"{restic_not_read(res.stderr)}")
            notes.append(f"✅ old snapshots tagged in {_no_login(r['repo'])}")
            # (one the plan keeps because files were suddenly gone: the job lets it go when its days are over. Not told: it looks)
            try:
                res = subprocess.run(["restic", "--no-lock", "snapshots", "--json", "--tag", "bm-held"] + (["--host", r["host"]] if r.get("host") else []),
                                     env=env, capture_output=True, text=True, timeout=600, stdin=subprocess.DEVNULL)
                kept = res.returncode != 0 or '"id"' in res.stdout
            except (OSError, subprocess.TimeoutExpired):
                kept = True
            if kept:
                RESTIC_LOGS_DIR.mkdir(parents=True, exist_ok=True)
                with open(RESTIC_LOGS_DIR / f".{draft['name']}.held", "a") as fh:
                    fh.write(note_hash(r["repo"]) + "\n")
        # 4. the job: its steps, limits, script and timer
        run["made"] = True
        self.state.setdefault("restic_jobs", []).append(draft)
        ok, msg = write_whole_job("restic", draft, self.state)
        if not ok:
            return f"The job couldn't be written ({msg}). (The old snapshots keep the extra tag: harmless.)"
        job["converted_to"] = draft["name"]
        job.pop("converting", None)
        save_state(self.state)
        run["done"] = True
        log_activity("backrest", f"Plan '{name}' converted to the normal job '{draft['name']}'",
                     "the plan's timer is off; turning it back on (and the job's off) undoes it")
        steps = len(draft.get("pre_steps") or [])
        out = [f"✅ '{draft['name']}' is a normal job now, running as you.", *notes, ""]
        if steps:
            out.append(f"⚠️ Its {steps} before-backup step(s) now run as you, not root: 🗄️ check them (a dump into a "
                       "root-owned folder, or docker without the docker group, would fail — the run says so with ⚠️).")
        need = []
        with contextlib.suppress(Exception):      # (a slow or odd folder: the window after this one looks again)
            locs = job_marker_locations("restic", draft)
            need = [i["location"] for i in marker_repair_items(self.state, locs, check_markers(locs))]
        if need:
            out += ["⚠️ It doesn't run yet: a normal job only backs up a folder that has its .sync marker (so an unplugged drive is never "
                    "taken for an empty folder). Not there yet:", *[f"  {x}" for x in need],
                    "You can make them in the window in front of this one. Until then nothing backs these folders up.", ""]
        out += ["To undo: turn the plan's timer back on (⏯ on the Backrest page) and this job's off.",
                "Run it once now (▶) to see the first run."]
        self.call_from_thread(self.refresh_all)
        self.call_from_thread(self._show_text, "🔄 Converted", "\n".join(out))
        # (offered, never made by itself: the folder may be a disk that isn't mounted now)
        self.call_from_thread(self._job_markers, "restic", draft, True)
        return ""

_attach_app_methods(_ModuleAppMethods)
