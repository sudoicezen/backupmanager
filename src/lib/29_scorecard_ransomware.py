# =========================================================================================
# --- 🛟 RECOVERY SCORECARD (3-2-1) & UNPROTECTED-DATA FINDER ---
# =========================================================================================
RULE_321 = """The 3-2-1 rule

Keep 3 copies of anything you can't lose (the original + 2 backups), on 2 different kinds of storage (e.g. this
disk and another disk / a NAS / the cloud), with 1 copy off-site (another building or the cloud) — so one broken
disk, one stolen or burnt-down computer, or one ransomware attack can't take everything.

How the scorecard counts:
• Copies — the original plus every backup job (restic, Borg, Kopia, Tar, Backrest) and one-way sync job that
  includes the folder.
• Storage — where each copy lives: the same disk, another disk in this computer, a network share, or a remote.
• Off-site — an rclone remote, SFTP / SSH host, S3 / B2 / Azure / GCS, a restic REST server, or a network share.
• Fresh — the newest successful backup is within its schedule (a daily job: about a day).
• Verified — a 🧪 Restore Drill proved files can be restored in the last 90 days (a repository check counts as
  half: it proves the repository is intact, not that your files come back).
• A folder inside another protected folder counts that folder's copies too (unless the job excludes it).
• A sync job mirrors the folder: it's a copy, but deletions and ransomware damage are mirrored too — it doesn't
  replace a versioned backup.
"""
OFFSITE_PREFIX = ("sftp:", "s3:", "b2:", "azure:", "gs:", "swift:", "rest:", "rclone:", "ssh://", "sftp://")


def _mount_of(path: str) -> tuple[str, str, str]:
    """(source, mount point, fs type) holding a local path."""
    best = ("", "/", "")
    p = os.path.realpath(path)
    for src, mp, typ in _proc_mounts():
        if (p == mp or p.startswith(mp.rstrip("/") + "/")) and len(mp) >= len(best[1]):
            best = (src, mp, typ)
    return best


_DISKS_OF: dict[str, frozenset] = {}


def disks_of(dev: str) -> frozenset:
    """The real drives under a mounted device (a partition's disk, LVM's / RAID's members; a ZFS dataset: its pool)."""
    if not dev.startswith("/dev/"):
        return frozenset([dev.split("/")[0]]) if dev else frozenset()
    if dev not in _DISKS_OF:
        rc, out = _run_quiet(["lsblk", "-s", "-n", "-l", "-o", "NAME,TYPE", "--", dev], timeout=10)
        _DISKS_OF[dev] = frozenset(f[0] for f in (ln.split() for ln in out.splitlines()) if len(f) == 2 and f[1] == "disk") \
            if rc == 0 else frozenset()
    return _DISKS_OF[dev]


def nothing_there(d: str) -> bool:
    """No such folder, or an empty one. (A backup folder right on the system disk, /mnt/backup say, has files in it: that one isn't
    a drive that's away. One that can't be read counts as having some.)"""
    try:
        return not os.listdir(d)
    except (FileNotFoundError, NotADirectoryError):
        return True
    except OSError:
        return False


def copy_place(dest: str, source: str) -> str:
    """Where a backup copy lives, relative to its source: offsite · network · other-disk · same-disk."""
    d = (dest or "").strip()
    if d.startswith(OFFSITE_PREFIX) or is_rclone_remote(d) or is_ssh_location(d) or re.match(r"^[a-z0-9]+://", d):
        return "offsite"
    if not d.startswith(("/", "~")):
        return "offsite"
    d = os.path.expanduser(d)
    if dest_not_mounted(d) and nothing_there(d):
        return "other-disk"       # (a USB disk put away after the backup, as it should be: its folder is the system disk's meanwhile)
    src_dev, _m1, _t1 = _mount_of(source)
    dst_dev, _m2, typ = _mount_of(d)
    if typ in NETWORK_FS:
        return "network"
    if dst_dev and dst_dev != src_dev and not (disks_of(src_dev) & disks_of(dst_dev)):
        return "other-disk"
    return "same-disk"       # (also another partition of the same drive: it dies with it)


def _log_time(kind: str, job: dict, prefix: str) -> float | None:
    log_dir = BR_LOG_DIR if kind == "backrest" else (RESTIC_LOGS_DIR if kind == "restic" else backup_logs_dir(kind))
    try:
        stem = f"{prefix}-{job_stem(kind, job)}"
        logs = sorted((q for q in Path(log_dir).glob(f"{stem}-*.log") if job_log_name_ok(stem, q.name)),
                      key=lambda q: q.stat().st_mtime)
        logs = logs[:1 + newest_real_check(logs)]
        if not logs:
            return None
        t = logs[-1].read_text(errors="replace")
        ok = ("RESULT: all repositories OK" in t) if prefix == "check" else \
            bool(re.search(r"RESULT: \d+ identical, \d+ changed since the backup, 0 failed", t))
        return logs[-1].stat().st_mtime if ok else None
    except OSError:
        return None


def cron_max_gap_days(expr: str) -> float | None:
    """Roughly the longest wait between two runs of a cron line (minute hour day-of-month month day-of-week).
    None = it never has to run again (@reboot)."""
    expr = (expr or "").strip()
    macros = {"@hourly": 1, "@daily": 1, "@midnight": 1, "@weekly": 7, "@monthly": 31, "@yearly": 366,
              "@annually": 366, "@reboot": None}
    if expr in macros:
        return macros[expr]
    f = expr.split()
    if len(f) != 5:
        return 1
    dom, mon, dow = f[2], f[3], f[4]
    if mon != "*":
        return 366   # a month list like 1,7 can leave half a year between runs
    if dom != "*":
        days = _cron_field_values(dom, 1, 31) if dow == "*" else None
        if days:      # ("*/2" is every other day, not monthly: overdue was said after a month)
            days = sorted(days)
            return float(max([b - a for a, b in zip(days, days[1:])] + [days[0] + 31 - days[-1]]))
        return 31
    if dow != "*":
        return 7
    return 1


def _sync_watcher_active(job: dict) -> bool:
    try:
        return subprocess.run(["systemctl", "--user", "is-active", "--quiet", sync_unit_name(job)],
                              capture_output=True, timeout=10).returncode == 0
    except (OSError, subprocess.TimeoutExpired):
        return True   # can't tell: don't cry wolf


def _sync_last_ok(job: dict) -> float | None:
    d = sync_run_dirs(job)["status"]
    with contextlib.suppress(OSError, ValueError):      # (its last GOOD run: one "busy" since then read as "no recent copy")
        return float((d / f"{job['id']}.ok").read_text().strip())
    try:
        ts, st = (d / f"{job['id']}.last").read_text().strip().split("|")[:2]
        return float(ts) if st == "ok" else None
    except (OSError, ValueError):
        return None


def _norm(p: str) -> str:
    return os.path.realpath(os.path.expanduser(p)).rstrip("/") or "/"


# What a backup job may be told not to remind you of (🔕, the home page's "why this mark"): things you chose not to set up.
# A failed run, a late backup or a check that found problems is never among them.
QUIET_KINDS = {"check": "no regular repository check", "drill": "no restore drill (never proven restorable)",
               "offsite": "no off-site copy", "copies": "fewer than 3 copies", "samedisk": "every copy on the same disk"}


def quiet_of(job: dict, *also: dict) -> set[str]:
    """The reminders JOB was told not to give. A 🔕 for "no check" / "no drill" ends when one is set up (on JOB or a job in
    ALSO that does its checks): from then on a failed or overdue drill or check is a problem, never a silenced tip."""
    on = {w for w in ("check", "drill") for x in (job, *also) if isinstance(x.get(w), dict) and x[w].get("enabled")}
    return {k for k in job.get("quiet") or [] if k in QUIET_KINDS and k not in on}


def recovery_scorecard(state: dict) -> tuple[list[dict], set[str]]:
    """One row per protected folder: every copy of it, how many / where / how fresh / verified.
    Also returns the local folders that hold backups (so they aren't suggested as 'unprotected')."""
    rows: dict[str, dict] = {}
    repo_dirs: set[str] = set()
    now = time.time()
    health = {r["key"]: r for r in backup_health(state)}

    def add(src: str, copy: dict) -> None:
        k = _norm(src)
        rows.setdefault(k, {"path": k, "copies": []})["copies"].append(copy)

    jobs = [("restic", j) for j in state.get("restic_jobs", [])] + \
        [(j.get("engine", "borg"), j) for j in state.get("backup_jobs", [])] + \
        [("backrest", j) for j in state.get("backrest_jobs", [])]
    for kind, j in jobs:
        h = health.get(f"{kind}:{j['name']}") or {}
        if kind == "backrest":
            # a merged plan backs up to every destination: each is a copy, with its own folders, drills and checks
            targets = [(d, [d.get("uri") or d.get("repo", "")], br_live_paths(d)) for d in br_dests(j)
                       if not d.get("disabled")]
        else:
            targets = [(j, [r["repo"] for r in restic_repos(j) if not r.get("disabled")], job_sources(j))]
        for owner, repos, sources in targets:
            for r in repos:
                if r and r.startswith(("/", "~")):
                    repo_dirs.add(_norm(r))
            drill, check = _log_time(kind, owner, "drill"), _log_time(kind, owner, "check")
            if owner is not j:   # a merged destination: the plan's own drill and check cover it now
                drill = max(drill or 0, _log_time(kind, j, "drill") or 0) or None
                check = max(check or 0, _log_time(kind, j, "check") or 0) or None
            excl = [_norm(e) for e in job_excluded_dirs(kind, owner)]
            for src in sources:
                for r in repos:
                    add(src, {"kind": "restic (Backrest)" if kind == "backrest" else kind,
                              "name": j.get("plan_id") or j["name"], "dest": r, "place": copy_place(r, src),
                              "versioned": True, "last": h.get("last_success"), "stale": bool(h.get("stale")),
                              "failed": h.get("last_ok") is False, "drill": drill, "check": check, "excl": excl,
                              "quiet": quiet_of(j, owner)})
    for j in state.get("syncs", []):
        if j.get("mode") not in ("oneway", "copy"):
            continue
        last = _sync_last_ok(j)
        # how long without a successful run counts as stale: scheduled syncs by their schedule; a sync only run by
        # hand (or @reboot) never goes stale. Real-time syncs only run when something changes — a quiet folder
        # isn't a problem, a watcher that isn't running is.
        trig = "manual" if j.get("paused") else (j.get("trigger") or "")    # (⏸ paused: runs by hand only)
        if trig == "realtime":
            stale = last is None or not _sync_watcher_active(j)
        else:
            gap = None if trig == "manual" else cron_max_gap_days(j.get("schedule") or "")
            stale = gap is not None and (last is None or now - last > (gap + 1) * 86400)
        for d in sync_dests(j):
            if d.startswith(("/", "~")):
                repo_dirs.add(_norm(d))
            add(j["source"], {"kind": "rsync" if j.get("tool") == "rsync" else "sync", "name": j.get("label") or j["id"],
                              "dest": d, "place": copy_place(d, j["source"]), "versioned": False,
                              "last": last, "stale": stale, "failed": False, "drill": None, "check": None})
    # a folder inside another protected folder is in that one's copies too (unless that job excludes it):
    # a sync of photos/library still has the versioned, drilled backup of photos behind it
    own = {k: list(r["copies"]) for k, r in rows.items()}
    for k in rows:
        have = {(c["kind"], c["name"], c["dest"]) for c in own[k]}
        for parent, cps in own.items():
            if parent == k or not _inside(k, parent):
                continue
            for c in cps:
                key = (c["kind"], c["name"], c["dest"])
                if key in have or any(_inside(k, e) for e in c.get("excl") or []):
                    continue
                have.add(key)
                rows[k]["copies"].append({**c, "place": copy_place(c["dest"], k), "via": parent})
    out = []
    for k, r in sorted(rows.items()):
        cps = r["copies"]
        places = {c["place"] for c in cps}
        media = 1 + len({"other" if p in ("other-disk",) else p for p in places if p != "same-disk"})
        offsite = bool(places & {"offsite", "network"})
        newest = max([c["last"] for c in cps if c["last"]] or [0]) or None
        fresh = any(c["last"] and not c["stale"] and not c["failed"] for c in cps)
        drilled = max([c["drill"] for c in cps if c["drill"]] or [0]) or None
        checked = max([c["check"] for c in cps if c["check"]] or [0]) or None
        verified = "drill" if drilled and now - drilled < 90 * 86400 else \
            ("check" if checked and now - checked < 35 * 86400 else "")
        total = 1 + len(cps)
        versioned = any(c["versioned"] for c in cps)
        problems, silenced = [], []
        # (what a backup job of it was told not to remind you of: 🔕 on the home page's "why"; never a failure or a late backup)
        # a folder's tip is silenced only when every backup with history of it was told so: one job's 🔕 never hides
        # what another job of the same folder (or of a folder around it) didn't choose
        vcs = [c for c in cps if c["versioned"]]
        quiet = set.intersection(*(set(c.get("quiet") or ()) for c in vcs)) if vcs else set()

        def want(text: str, key: str = "") -> None:
            (silenced if key and key in quiet else problems).append(text)
        if total < 3:
            want(f"only {total} cop{'y' if total == 1 else 'ies'} (3 recommended)", "copies")
        if media < 2:
            want("every copy is on the same disk", "samedisk")
        if not offsite:
            want("no off-site copy", "offsite")
        if not versioned:
            want("only mirrored (no history)")
        if not fresh:
            want("no recent successful backup")
        if versioned and not verified and not drilled:     # (a sync has nothing to drill: "only mirrored" says what's missing)
            want("never proven restorable", "drill")
        if drilled and now - drilled >= 90 * 86400 and verified != "check":
            want("last restore drill over 90 days ago", "drill")
        grade = "✅" if not problems else ("🔴" if (not fresh or total < 2) else "🟡")
        out.append({**r, "total": total, "media": media, "offsite": offsite, "newest": newest, "fresh": fresh,
                    "verified": verified, "problems": problems, "silenced": silenced, "grade": grade, "drilled": drilled,
                    "versioned": versioned,
                    "checked": checked})
    return out, repo_dirs


def health_reasons(row: dict, card: list[dict], late: list[str]) -> list[dict]:
    """Why a backup job on the home page has its mark, one line each: ❌ fix it, ⚠️ have a look, 💡 could be safer (fine if
    you chose it, and can be 🔕 silenced), ✅ what's fine. ROW is its backup_health row, CARD recovery_scorecard's rows, LATE
    sync_overdue's lines."""
    j, kind, name = row["job"], row["kind_raw"], row["name"]
    quiet = quiet_of(j)
    out: list[dict] = []

    def say(level: str, text: str, key: str = "") -> None:
        out.append({"level": level, "text": text, "key": key, "silenced": bool(key and key in quiet)})
    when = (lambda t: time.strftime("%Y-%m-%d %H:%M", time.localtime(t)))
    if row.get("off"):
        say("info", "⏸ Not watched: it's switched off in ✅ What's Checked, or its timer is off. It never shows as late.")
    if row["last_ok"] is False:
        say("bad", f"❌ Its last run failed ({when(row['last_time'])}). The reason is in its log: 📜 Logs, or ≡ Actions on its page.")
    if row.get("needs_repair"):
        say("bad", "❌ Its repository's index is damaged. Open its page: ≡ Actions → Repair.")
    if row.get("broken"):
        say("bad", f"❌ {row['broken']}. 🩺 Setup Doctor writes it again.")
    for part in row["check"].split(" · "):
        if "❌" in part:
            say("bad", f"❌ {'The last restore drill' if part.startswith('drill') else 'The last repository check'}: "
                       f"{part.replace('❌', '').strip()}. Your backup may not come back whole: look at its log.")
    if row.get("stale"):
        say("look", "⚠️ No successful backup " + (f"for {fmt_age(row['age'])}" if row.get("age") is not None else "yet") +
            f", and it should run {row['schedule']}. Is the computer off at that time, or a disk away?")
    if row.get("running"):
        say("info", f"⏳ It's running now (started {fmt_age((time.time() - row['running']) / 86400)}): a first copy can take long.")
    if row.get("warned"):
        say("look", "⚠️ Its last run left some files out (they couldn't be read). The list: 📄 Logs › Skipped files.")
    for x in late:
        if x.startswith(f"{name} (its "):
            say("look", f"⚠️ {x[len(name) + 1:]}: it's set up but hasn't finished in time.")
    for part in row["check"].split(" · "):
        if "unfinished" in part or "not tested" in part or "in use each time" in part:
            say("look", f"⚠️ {'Restore drill' if part.startswith('drill') else 'Repository check'}: {part}.")
    has = {w: isinstance(j.get(w), dict) and bool(j[w].get("enabled")) for w in ("check", "drill")}
    if kind in ("restic", "borg", "kopia", "tar", "backrest"):
        if not has["check"]:
            say("tip", "💡 No regular repository check. A check finds damaged data in the backup before you need it. "
                       "Fine to skip if you check it another way.", "check")
        if not has["drill"]:
            say("tip", "💡 No restore drill. A drill brings a few files back and compares them: the only real proof your "
                       "backup comes back. Fine to skip if you test restores yourself.", "drill")
    mine = [r for r in card if any(c["name"] == name and c["kind"] == row["kind"] for c in r["copies"])]
    for text, key, why in (("no off-site copy", "offsite", "every copy is in this building: a fire, a flood or a theft takes them all"),
                           ("every copy is on the same disk", "samedisk", "one broken disk takes the files and their backup"),
                           ("cop", "copies", "3 copies (the files and 2 backups) is the usual advice")):
        hit = [r["path"] for r in mine if any(text in p and (key != "copies" or p.startswith("only")) for p in r["problems"] + r["silenced"])]
        if hit:
            shown = ", ".join(hit[:3]) + (f" and {len(hit) - 3} more" if len(hit) > 3 else "")
            what = text if key != "copies" else "fewer than 3 copies"
            say("tip", f"💡 {shown}: {what} ({why}). Fine if you chose it.", key)
    if not any(x["level"] in ("bad", "look") for x in out) and row["last_ok"] and not row.get("off"):
        say("ok", f"✅ Its last run worked ({when(row['last_time'])})." + "".join(f" {x}." for x in row["check"].split(" · ") if "✅" in x))
    return out


def find_unprotected(state: dict, protected: list[str], repo_dirs: set[str]) -> list[dict]:
    """Places that usually matter but no backup job covers: home folders, /etc, database folders, container data,
    compose stacks and mounted data drives."""
    cands: dict[str, str] = {}

    def cand(p: str, why: str) -> None:
        if p and os.path.isdir(p):
            cands.setdefault(_norm(p), why)
    try:
        for d in Path("/home").iterdir():
            if d.is_dir() and not d.name.startswith("."):
                cand(str(d), "a home folder")
    except OSError:
        pass
    cand(str(HOME), "your home folder")
    cand("/etc", "system settings (/etc)")
    for d, why in (("/var/lib/postgresql", "PostgreSQL databases"), ("/var/lib/mysql", "MySQL / MariaDB databases"),
                   ("/var/lib/mongodb", "MongoDB databases"), ("/var/lib/redis", "Redis data"),
                   ("/var/www", "web sites (/var/www)"), ("/srv", "served data (/srv)")):
        cand(d, why)
    for eng, stacks in (state.get("compose_stacks") or {}).items():
        for n, st in stacks.items():
            cand(st.get("dir", ""), f"{eng} compose stack {n}")
    unseen = []
    for eng in ("docker", "podman"):
        if not shutil.which(eng):
            continue
        # (-a: a container that's stopped has data too)
        rc, ids = _run_quiet([eng, "ps", "-aq"], timeout=15)
        out = "[]"
        if rc == 0 and ids.split():
            rc, out = _run_quiet([eng, "inspect", *ids.split()], timeout=30)
        try:
            found = json.loads(out) if rc == 0 else None
        except ValueError:
            found = None
        if found is None:      # (no answer isn't "no containers")
            unseen.append(eng)
            continue
        for c in found:
            name = (c.get("Name") or "").lstrip("/")
            off = "" if (c.get("State") or {}).get("Running", True) else " (stopped)"
            for m in c.get("Mounts") or []:
                src = m.get("Source") or ""
                if m.get("Type") in ("bind", "volume") and src.startswith("/") and not src.endswith(".sock") and \
                        not src.startswith(("/etc/", "/dev", "/proc", "/sys", "/run", "/var/run")) and \
                        not re.fullmatch(r"[0-9a-f]{64}", m.get("Name") or ""):
                    cand(src, f"data of container {name}{off}")
    for src, mp, typ in _proc_mounts():
        if typ in ("ext4", "xfs", "btrfs", "zfs", "ntfs", "ntfs3", "exfat", "vfat", "f2fs") and \
                mp.startswith(("/mnt/", "/media/", "/srv/", "/data", "/storage", "/tank")):
            cand(mp, f"a data drive ({typ})")
    prot = [_norm(p) for p in protected]
    ignored = {_norm(p) for p in state.get("recovery_ignore", [])}
    out = []
    for p, why in sorted(cands.items()):
        if p in ignored:
            continue
        if any(_inside(p, q) for q in prot):
            continue                                   # fully covered
        if any(_inside(p, r) or _inside(r, p) and r == p for r in repo_dirs):
            continue                                   # it's where backups are kept
        partly = [q for q in prot if _inside(q, p)]
        holds = [r for r in repo_dirs if _inside(r, p)]
        out.append({"path": p, "why": why, "partly": partly, "holds_backups": holds})
    for eng in unseen:
        p = f"{eng.capitalize()} containers"
        if p not in set(state.get("recovery_ignore", [])):
            out.append({"path": p, "why": f"couldn't look: {eng} doesn't answer (is it running, and may your user use it?)",
                        "partly": [], "holds_backups": [], "unseen": eng})
    return out


# =========================================================================================
# --- 🔒 RANSOMWARE PROTECTION: could something that takes over this computer delete its backups? ---
# =========================================================================================
RANSOM_GUIDE = """Ransomware (or anyone who takes over this computer) can delete the backups too — if this computer is
allowed to. A backup only survives that if the place it's stored refuses deletions from here.

Ways to get there, from simplest:

1. Append-only Borg repositories
   Borg can mark a repository append-only: new backups are added, nothing is ever really deleted (a delete is
   only recorded, and can be undone on the server). 🔒 Make Borg Append-only does it here.
   ⚠ Pruning then no longer frees space — prune from a trusted machine, or switch it off briefly.
   Over SSH it's even better to force it on the server, in ~/.ssh/authorized_keys of the backup account:
     command="borg serve --append-only --restrict-to-path /path/to/repo",restrict ssh-ed25519 AAAA… backup-key
   (use a key that's only for backups — that line stops the key from doing anything else).

2. restic with an append-only REST server
   On another machine (a NAS, a Raspberry Pi…), run restic's rest-server with --append-only, or rclone:
     rest-server --path /srv/restic --append-only --private-repos
     rclone serve restic --addr :8000 --append-only /srv/restic
   and use rest:http://that-machine:8000/repo as the repository. Backups can be added, not deleted. Prune on the
   server itself.

3. Cloud storage keys that can't delete
   • Backblaze B2: create an application key for the bucket WITHOUT the deleteFiles capability, and keep the
     bucket's "keep all versions" lifecycle. With rclone, also set hard_delete = false (the default).
   • S3 / Wasabi / MinIO: turn on Object Lock (governance or compliance mode) with a retention period, or give the
     key a policy without s3:DeleteObject.
   • Restic / Kopia over such a remote: backups still work; forget / prune must run from somewhere that has a
     deleting key.

4. An offline copy
   A USB disk you plug in now and then, back up to, and unplug (rotate two). Nothing on the network can touch it.

5. ZFS replication with a protected history
   Tick "Protect the copy's history" on a new replication: the other machine only lets this one add snapshots
   (they're held there), never delete them. Thin them on that machine.

6. Snapshots on the backup server
   ZFS or Btrfs snapshots taken by the backup server itself (not by this computer) protect even a repository
   this computer can write to.
"""


BORG_LOCAL_APPEND_ONLY = ("Borg repository is append-only — but it's on this computer, which can switch that back or "
                          "delete its folder: keep a copy it can't reach too")


def ransom_assess(dest: str, engine: str) -> tuple[str, str]:
    """(grade, why) — can this computer delete what's stored at dest?"""
    d = (dest or "").strip()
    if d.startswith("rest:"):
        return "🟡", "REST server — protected only if it runs with --append-only (can't be seen from here)"
    if engine == "borg":
        rc, out = _run_quiet(["borg", "config", d, "append_only"], timeout=30) if shutil.which("borg") else (1, "")
        if rc == 0 and out.strip() == "1":
            # (`borg config` works only on a repository on this computer — which this computer can switch back, or
            # delete the folder of: append-only here slows a mistake, it doesn't stop ransomware)
            return "🟡", BORG_LOCAL_APPEND_ONLY
        if d.startswith(("ssh://",)) or is_ssh_location(d):
            return "🟡", "Borg over SSH — protected only if the server forces --append-only for this key"
        return "❌", "Borg repository isn't append-only — this computer can delete or prune it"
    if d.startswith("sftp:") or is_ssh_location(d):
        return "❌", "SFTP / SSH — this computer's key can delete files there"
    if is_rclone_remote(d) or d.startswith(("rclone:", "s3:", "b2:", "azure:", "gs:")):
        name = d.split(":", 2)[1] if d.startswith("rclone:") else d.split(":", 1)[0]
        try:
            rt = remote_type(name) if (is_rclone_remote(d) or d.startswith("rclone:")) else name
        except Exception:  # noqa: BLE001
            rt = name
        return "🟡", (f"cloud / remote storage ({rt or 'remote'}) — protected only if its key can't delete, or "
                      "Object Lock / versioning is on (can't be seen from here)")
    if d.startswith(("/", "~")):
        typ = _mount_of(os.path.expanduser(d))[2]
        if typ in NETWORK_FS:
            return "❌", f"network share ({typ}) — writable from here, so deletable"
        return "❌", "on this computer — anything that takes it over can delete it"
    return "🟡", "unknown storage"


def ransom_report(state: dict) -> list[dict]:
    rows = []
    for kind, lst in (("restic", state.get("restic_jobs", [])), ("engine", state.get("backup_jobs", [])),
                      ("backrest", state.get("backrest_jobs", []))):
        for j in lst:
            eng = j.get("engine", "borg") if kind == "engine" else "restic"
            repos = [r["repo"] for r in restic_repos(j)] if kind != "backrest" else \
                [d.get("uri") or d.get("repo", "") for d in br_dests(j) if not d.get("disabled")]     # (a merged plan has several)
            for r in repos:
                g, why = ransom_assess(r, eng)
                rows.append({"grade": g, "job": j.get("plan_id") or j["name"], "engine": eng, "kind": kind,
                             "repo": r, "why": why, "jobref": j})
    for j in state.get("syncs", []):
        if j.get("mode") in ("oneway", "copy"):
            for d in sync_dests(j):
                g, why = ransom_assess(d, "sync")
                rows.append({"grade": "❌" if g != "✅" else g, "job": j.get("label") or j["id"], "engine": "sync",
                             "kind": "sync", "repo": d, "why": why + " — and a mirror copies damage across",
                             "jobref": j})
    for j in state.get("replications", []):
        if j.get("fs") != "zfs":
            continue
        prot = bool(j.get("protect"))
        rows.append({"grade": "✅" if prot else "🟡", "job": j["name"], "engine": "replication", "kind": "rep",
                     "repo": f"{j['host']}:{j['target']}", "jobref": j,
                     "why": ("history protected: this computer can add snapshots there, not delete them" if prot else
                             "this computer may delete snapshots on the copy (to thin them) — a new replication with "
                             "\"Protect the copy's history\" ticked can't")})
    return rows


