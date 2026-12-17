# ── What a job will (and won't) be able to back up or sync: the precheck ─────────────────────────────────────────────
# A backup only needs to READ each file and to open (read + x) each folder — every folder on the way from / too. A sync
# also needs to WRITE on the other side (both sides for a two-way sync). The kernel answers (find -readable /
# -executable / -writable use access(2): ACLs and every group count) — and it's asked AS THE JOB RUNS: through
# systemd-run --user, so with the groups your timer has (a group you were added to reaches your background services
# only after a restart), not the app's own. Each item is then explained: which rule applied (owner, group or everyone
# else — Linux uses the first that fits, never the best of the three) and what fixes it.

ACCESS_SCAN_LIMIT = 20000        # items listed per check (a huge tree: "checked the first N")
ACCESS_SCAN_SECS = 60            # per folder

ACCESS_SCAN_BASH = r'''
echo "@ID $(id -u) $(id -G)"
for P in "$@"; do
    M="${P%%:*}"; D="${P#*:}"
    [ -n "$D" ] || continue
    # (-H: the folder may be a link, as a sync's side: what it leads to is looked at)
    # every folder on the way there needs x (open); the folder itself must be there
    A="$D"; while [ "$A" != / ] && [ -n "$A" ]; do A=$(dirname -- "$A"); [ -x "$A" ] || echo "@PATH $A"; done
    if [ ! -e "$D" ]; then echo "@MISSING $D"; continue; fi
    if [ "$M" = b ]; then      # (a backup's folder: one that is a link is skipped by the run)
        [ -L "${D%/}" ] && { echo "@LINK $D"; continue; }
        M=r
    fi
    if [ "$M" = r ]; then
        timeout __SECS__ find -H "$D" \( -type d \( ! -readable -o ! -executable \) -printf '@R %y\t%U\t%G\t%m\t%u\t%g\t%p\n' -prune \) \
            -o \( ! -type d ! -type l ! -readable -printf '@R %y\t%U\t%G\t%m\t%u\t%g\t%p\n' \) 2>/dev/null | head -n __LIMIT__
    else
        timeout __SECS__ find -H "$D" \( -type d \( ! -readable -o ! -executable -o ! -writable \) -printf '@W %y\t%U\t%G\t%m\t%u\t%g\t%p\n' -prune \) \
            -o \( ! -type d ! -type l ! -readable -printf '@W %y\t%U\t%G\t%m\t%u\t%g\t%p\n' \) 2>/dev/null | head -n __LIMIT__
        # (a file: read is enough — rsync / rclone write a new copy and rename it, which needs the FOLDER writable)
    fi
    # ($PIPESTATUS = its first number. Not in braces: systemd, which runs this, replaces those with nothing)
    [ "$PIPESTATUS" = 124 ] && echo "@TIMEOUT $D"
done
exit 0
'''.replace("__SECS__", str(ACCESS_SCAN_SECS)).replace("__LIMIT__", str(ACCESS_SCAN_LIMIT))


def job_access_targets(kind: str, job: dict) -> list[tuple[str, str]]:
    """(mode, folder) the job needs on THIS computer: r = read (a source), w = read + write (a sync's other side, both
    sides of a two-way sync), b = read, for a backup (a link isn't followed there). Remotes (rclone, ssh) are checked by their own tools, not here."""
    out: list[tuple[str, str]] = []
    if kind == "sync" and job.get("trigger") == "cron-root":
        return []                  # (runs as root: it reads everything — checking it as you would only mislead)
    if kind == "sync":
        two = job.get("mode") in ("bisync", "twoway")
        src = job.get("source", "")
        if src.startswith("/"):
            out.append(("w" if two else "r", src))
        out += [("w", d) for d in sync_dests(job) if str(d).startswith("/")]
    elif kind in ("restic", "borg", "kopia", "tar"):
        out = [("b", s) for s in job_sources(job) if str(s).startswith("/")]
    return list(dict.fromkeys(out))


def access_scan(targets: list[tuple[str, str]]) -> dict:
    """Ask the kernel what can't be read / written, as the job would run. → {"uid", "gids", "items": [...],
    "path": [...folders on the way it can't open], "missing": [...], "timeout": [...], "how": str}"""
    args = [f"{m}:{d}" for m, d in targets]
    cmd = ["bash", "-c", ACCESS_SCAN_BASH, "bm-access", *args]
    how = "as this app runs"
    if shutil.which("systemd-run") and "PYTEST_CURRENT_TEST" not in os.environ and not DEMO:
        # (as your timers: the user manager's groups — not this window's)
        cmd = ["systemd-run", "--user", "--quiet", "--wait", "--pipe", "--collect", "-p", "RuntimeMaxSec=600", *cmd]
        how = "as your scheduled jobs run"
    res = {"uid": os.getuid(), "gids": list(os.getgroups()), "items": [], "path": [], "missing": [], "link": [], "timeout": [],
           "how": how, "error": ""}
    try:
        # (errors=: a name that isn't UTF-8 — an old disk's caf\xe9.txt — ended the whole app)
        p = subprocess.run(cmd, capture_output=True, text=True, errors="replace", stdin=subprocess.DEVNULL,
                           timeout=ACCESS_SCAN_SECS * max(1, len(args)) + 60)
        out = p.stdout
        if p.returncode != 0 and not out.startswith("@ID") and cmd[0] == "systemd-run":
            # (no user session bus — over ssh without linger): as this app, said so
            p = subprocess.run(cmd[cmd.index("bash"):], capture_output=True, text=True, errors="replace", stdin=subprocess.DEVNULL,
                               timeout=ACCESS_SCAN_SECS * max(1, len(args)) + 60)
            out, res["how"] = p.stdout, "as this app runs (your background services couldn't be reached)"
    except (OSError, subprocess.TimeoutExpired) as e:
        res["error"] = "it took too long" if isinstance(e, subprocess.TimeoutExpired) else str(e)
        return res
    if not out.startswith("@ID"):     # (never an all-clear from a check that didn't run)
        res["error"] = (p.stderr or "").strip()[-200:] or "the check didn't run"
        return res
    for line in out.splitlines():
        if line.startswith("@ID "):
            nums = [int(x) for x in line[4:].split() if x.isdecimal()]
            if nums:
                res["uid"], res["gids"] = nums[0], nums[1:]
        elif line.startswith(("@R ", "@W ")):
            f = line[3:].split("\t", 6)      # (a name may hold a tab)
            if len(f) == 7:
                y, uid, gid, mode, user, group, path = f
                res["items"].append({"need": "write" if line[1] == "W" else "read", "type": y, "uid": int(uid),
                                     "gid": int(gid), "mode": int(mode, 8), "user": user, "group": group, "path": path})
        elif line.startswith("@PATH "):
            res["path"].append(line[6:])
        elif line.startswith("@MISSING "):
            res["missing"].append(line[9:])
        elif line.startswith("@LINK "):
            res["link"].append(line[6:])
        elif line.startswith("@TIMEOUT "):
            res["timeout"].append(line[9:])
    res["path"] = list(dict.fromkeys(res["path"]))
    return res


def _login_groups(uid: int) -> set[int]:
    """The groups you're in by /etc/group (what a NEW login gets) — to tell "not in it" from "not in it yet"."""
    try:
        import grp
        import pwd
        pw = pwd.getpwuid(uid)
        return {pw.pw_gid} | {g.gr_gid for g in grp.getgrall() if pw.pw_name in g.gr_mem}
    except (KeyError, ImportError):
        return set()


def access_why(it: dict, uid: int, gids: list[int]) -> tuple[str, str]:
    """(why, fix) for one item, in plain words — the rule Linux used (owner, else group, else everyone else)."""
    m, folder = it["mode"], it["type"] == "d"
    need = "read and open" if folder and it["need"] == "read" else ("change" if it["need"] == "write" else "read")
    bits = {"r": 4, "w": 2, "x": 1}
    want = ["r", "x"] if folder else ["r"]
    if it["need"] == "write":
        want = want + ["w"]

    def has(shift: int) -> bool:
        return all((m >> shift) & bits[b] for b in want)
    perm = stat.filemode(m | (stat.S_IFDIR if folder else stat.S_IFREG))
    if it["uid"] == uid:
        if has(6):
            return (f"yours ({perm}), and its owner permissions allow it - something else blocks it (an ACL, "
                    "SELinux / AppArmor, or a read-only mount)", "look at: getfacl, and the mount's options")
        return (f"yours, but the owner permissions ({perm[1:4]}) don't let you {need} it - Linux uses the owner's "
                "permissions for the owner, even when the group's would allow more",
                f"chmod u+{''.join(want)} '{it['path']}'" + (" (-R for everything inside)" if folder else ""))
    if it["gid"] in gids:
        if has(3):
            return (f"its group ({it['group']}) is one of yours and allows it ({perm}) - something else blocks it "
                    "(an ACL, SELinux / AppArmor, or a read-only mount)", "look at: getfacl, and the mount's options")
        return (f"owned by {it['user']}; you're in its group {it['group']}, but the group may not {need} it "
                f"({perm[4:7]})", f"its owner (or sudo): chmod g+{''.join(want)} '{it['path']}'")
    if it["gid"] in _login_groups(uid):
        return (f"owned by {it['user']}, group {it['group']}: you were added to {it['group']}, but your scheduled "
                "jobs don't have that group yet (it reaches them only after a restart)",
                "log out and back in - or restart the computer - then check again")
    if has(0):
        return (f"owned by {it['user']}:{it['group']} ({perm}), and everyone may {need} it - something else blocks "
                "it (an ACL, SELinux / AppArmor, or a read-only mount)", "look at: getfacl, and the mount's options")
    fix = ("often a Docker container running as root, or a folder Docker made: run the container as you (PUID/PGID or "
           "user:), make its folders yourself first - then: sudo chown -R you: the folder"
           if it["user"] == "root" or it["uid"] == 0 else
           f"belongs to another user ({it['user']}): ask them, or sudo chown / chmod - for a container, set its "
           "PUID/PGID to yours")
    if it["group"] == "docker":
        fix += ". Don't join the docker group for this: that group can do anything root can"
    return (f"owned by {it['user']}:{it['group']} ({perm}) - you're not the owner, not in group {it['group']}, and "
            f"everyone else may not {need} it", fix)


def access_report_text(kind: str, job: dict, res: dict) -> tuple[str, int]:
    """The precheck as text, and how many problems it found (0 = everything can be read / written; -1 = the check
    couldn't be done — never an all-clear)."""
    name = job.get("plan_id") or job.get("name") or "?"
    if res.get("error"):
        return (f"🔍 '{name}': the check couldn't be done ({res['error']}).\nNothing is known yet - try again, or "
                "look at the run's own report after its next run (Logs › 📄 Skipped Files).", -1)
    n = len(res["items"]) + len(res["path"]) + len(res["missing"]) + len(res.get("link") or [])
    head = [f"🔍 What '{name}' can and can't {'sync' if kind == 'sync' else 'back up'}",
            f"Checked {res['how']} (user id {res['uid']}, groups {' '.join(map(str, res['gids'])) or '-'}).", ""]
    if not n and not res["timeout"]:
        return "\n".join(head + ["✅ Everything is readable" + (" and writable where it needs to be." if kind == "sync"
                                                              else ".")]), 0
    lines = head[:]
    if res["missing"]:
        lines += ["== Not there (moved, renamed, or a drive that isn't plugged in) =="] + \
                 [f"  {p}" for p in res["missing"]] + [""]
    if res.get("link"):
        lines += ["== A link to a folder: the backup skips it. Edit the job to use the folder it leads to =="] + \
                 [f"  {p}  →  {os.path.realpath(p)}" for p in res["link"]] + [""]
    if res["path"]:
        lines += ["== A folder on the way can't be opened (it needs x) - everything below it is out of reach =="] + \
                 [f"  {p}" for p in res["path"]] + [""]
    mounts = container_mounts() if any(i["uid"] != res["uid"] for i in res["items"]) else []
    named = False
    for need, title in (("read", f"== Can't be read: they'd be left out of every run ({{}}) =="),
                        ("write", "== Can't be changed here: the sync would fail on these ({}) ==")):
        its = [i for i in res["items"] if i["need"] == need]
        if not its:
            continue
        lines.append(title.format(len(its)))
        for it in its[:2000]:
            why, fix = access_why(it, res["uid"], res["gids"])
            lines += [f"  {it['path']}{'/' if it['type'] == 'd' else ''}", f"      why: {why}", f"      fix: {fix}"]
            cw = container_why(it["path"], mounts, res["uid"], it["uid"], it["user"]) if it["uid"] != res["uid"] else ""
            if cw:
                lines.append(f"      🐳 {cw}")
                named = True
        if len(its) > 2000:
            lines.append(f"  … and {len(its) - 2000} more")
        lines.append("")
    if res["timeout"]:
        lines += [f"⏱ Only partly checked (over {ACCESS_SCAN_SECS} s): " + ", ".join(res["timeout"]), ""]
    if len(res["items"]) >= ACCESS_SCAN_LIMIT:
        lines += [f"(the first {ACCESS_SCAN_LIMIT} are listed)", ""]
    if named:
        lines += ["🐳 Step by step for a container: its page (the Docker / Podman add-on) › Enter on it › 🧑 Make the",
                  "   files it writes yours.", ""]
    lines += ["A folder listed is left out with everything in it. Files made later (a container writing as root next",
              "week) show up in the run's own ⚠️ report (Logs › 📄 Skipped Files)."]
    return "\n".join(lines), n


def container_mounts() -> list[dict]:
    """Running containers (docker / podman you can use without sudo) and what they mount WRITABLE: [{"name", "engine",
    "rootless", "user" (Config.User: its user: setting or the image's own USER), "puid", "pgid", "src", "dst",
    "type", "volume"}] — one per mount. [] when none can be read. Only those fields are kept (never the rest of a
    container's environment: passwords live there). For the 🔍 check: a file you can't read, inside a folder a
    container writes to, is explained by that container."""
    out: list[dict] = []
    for eng in ("docker", "podman"):
        if not shutil.which(eng):
            continue
        if eng == "podman" and not (HOME / ".local" / "share" / "containers").is_dir():
            continue   # (never set podman up for someone who doesn't use it — Fedora ships it)
        rc, ids = _run_quiet([eng, "ps", "-q"], timeout=15)
        if rc != 0 or not ids.split():
            continue
        try:   # (stdout alone, whatever the exit code: a container that stopped meanwhile mustn't hide the others)
            r = subprocess.run([eng, "inspect", *ids.split()], capture_output=True, text=True, timeout=30,
                               stdin=subprocess.DEVNULL)
            items = json.loads(r.stdout or "[]")
        except (OSError, subprocess.TimeoutExpired, ValueError):
            continue
        rootless = eng == "podman"
        if eng == "docker":
            rc, info = _run_quiet(["docker", "info", "--format", "{{json .SecurityOptions}}"], timeout=15)
            rootless = rc == 0 and "rootless" in info
        for c in items or []:
            env = {k: v for k, _s, v in (e.partition("=") for e in (c.get("Config") or {}).get("Env") or [])
                   if k in ("PUID", "PGID", "PLEX_UID", "PLEX_GID")}
            base = {"name": (c.get("Name") or "").lstrip("/"), "engine": eng, "rootless": rootless,
                    "user": str((c.get("Config") or {}).get("User") or ""),
                    "puid": env.get("PUID", env.get("PLEX_UID", "")), "pgid": env.get("PGID", env.get("PLEX_GID", ""))}
            for m in c.get("Mounts") or []:
                src = str(m.get("Source") or "")
                if src.startswith("/") and m.get("Type") in ("bind", "volume") and not src.endswith(".sock") \
                        and m.get("RW") is not False:   # (a read-only mount can't have written anything)
                    out.append({**base, "src": os.path.realpath(src), "dst": str(m.get("Destination") or ""),
                                "type": m.get("Type"), "volume": str(m.get("Name") or "")})
    return out


def container_why(path: str, mounts: list[dict], uid: int, owner_uid: int | None = None, owner: str = "") -> str:
    """Which running container writes where this path is, and why its files aren't yours ('' = none does).
    owner_uid / owner: who the file belongs to (a database image starts as root, then writes as its own user)."""
    real = os.path.realpath(path)
    hits = [m for m in mounts if real == m["src"] or real.startswith(m["src"].rstrip("/") + "/")]
    if not hits:
        return ""
    longest = max(len(m["src"]) for m in hits)
    hits = [m for m in hits if len(m["src"]) == longest]
    # (several mount the same folder: the one that explains it first — not one that runs as you)
    hits.sort(key=lambda m: (m["puid"] == str(uid) or m["user"].split(":")[0] == str(uid)))
    best = hits[0]
    who = f"container {best['name']} ({best['engine']})" + \
        (f" (and {', '.join(m['name'] for m in hits[1:])})" if len(hits) > 1 else "")
    if best["type"] == "volume":
        return (f"{who} keeps it in a named volume ({best['volume'] or '?'}), in a folder only root may open. Mount a "
                "folder of yours instead (a bind mount), or back the volume up with a dump / root job")
    if best.get("rootless"):
        fix = ("podman unshare chown -R 0:0 <folder>" if best["engine"] == "podman" else
               "docker run --rm -v <folder>:/x alpine chown -R 0:0 /x")
        return (f"{who} is rootless: its own users are 'sub-ids' on this computer ({owner or owner_uid}), neither "
                "you nor root - a PUID won't fix that. Run it so its user is you (podman: userns_mode: keep-id), or "
                f"give the files back to you once: {fix}")
    gid = os.getgid()
    owner = owner or (str(owner_uid) if owner_uid is not None else "another user")
    if best["user"]:
        u = best["user"].split(":")[0]
        if u in ("0", "root"):
            return f"{who} runs as root (user: {best['user']}): set user: \"{uid}:{gid}\" if the image allows it"
        if u != str(uid):
            return (f"{who} runs as user {best['user']} (its user: setting, or the image's own USER), not you "
                    f"({uid}): set user: \"{uid}:{gid}\" if the image allows it")
        return f"{who} runs as you, but this was written as {owner}: made by a plain 'docker exec' (root)?"
    if best["puid"]:
        if best["puid"] != str(uid):
            return (f"{who} has PUID={best['puid']}, not you ({uid}) - set PUID={uid} / PGID={gid}, then restart it "
                    "(its files need a chown once)")
        return (f"{who} has PUID={best['puid']} (you), but this was still written as {owner}: made before "
                "PUID was set (chown it once), the image ignores PUID, or a plain 'docker exec' (root) made it - use "
                "docker exec -u")
    if owner_uid not in (None, 0):
        return (f"{who} starts as root and writes as its own user ({owner or owner_uid}) - usual for database images "
                f"(postgres, mariadb, redis). Back the database up with a dump step instead, or run it with "
                f"user: \"{uid}:{gid}\" where the image supports that")
    return (f"{who} runs as root (no user: and no PUID): files it writes are root's. Set PUID={uid} / PGID={gid} "
            f"(LinuxServer, hotio images) or user: \"{uid}:{gid}\", then chown its folder once")
