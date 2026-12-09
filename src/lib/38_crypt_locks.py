# --- 🔐 rclone crypt: an encrypted folder on top of a cloud remote ---
CRYPT_SKIP_TYPES = {"crypt", "local", "alias", "union", "combine", "chunker", "hasher", "compress", "memory"}


def crypt_wrappers() -> dict[str, str]:
    """{crypt remote name: what it encrypts into ('gdrive:encrypted')}."""
    return {n: c.get("remote", "") for n, c in rclone_config_dump().items() if c.get("type") == "crypt"}


def crypt_for(remote: str) -> str | None:
    """An existing crypt remote layered on this remote ('gdrive' → 'gdrive-crypt'), if there is one."""
    r = remote.rstrip(":")
    for n, target in crypt_wrappers().items():
        if target.split(":", 1)[0] == r:
            return n
    return None


def remote_type(remote: str) -> str:
    return (rclone_config_dump().get(remote.rstrip(":")) or {}).get("type", "")


def plain_cloud_remote(spec: str) -> str | None:
    """'gdrive:Photos' → 'gdrive' when gdrive is a real cloud remote (not crypt / local / alias…)."""
    s = spec[len("rclone:"):] if spec.startswith("rclone:") else spec
    if not is_rclone_remote(s):
        return None
    name = s.split(":", 1)[0]
    t = remote_type(name)
    return name if t and t not in CRYPT_SKIP_TYPES else None


def create_crypt_remote(name: str, target: str, pw: str, pw2: str) -> tuple[bool, str]:
    """rclone config create NAME crypt remote=TARGET … (file and folder names encrypted too)."""
    args = ["rclone", "config", "create", name, "crypt", f"remote={target}", "filename_encryption=standard",
            "directory_name_encryption=true", f"password={pw}"] + ([f"password2={pw2}"] if pw2 else []) + \
        ["--obscure", "--non-interactive"]
    fh_keep(rclone_config_path(), f"before adding the encrypted remote {name}:")
    rc, out = _run_quiet(args, timeout=60)
    if rc != 0 and "unknown flag" in out:
        args = [a for a in args if a != "--non-interactive"]
        rc, out = _run_quiet(args, timeout=60)
    return rc == 0, ("" if rc == 0 else out.strip()[-400:])


def crypt_switch_spec(spec: str, crypt: str) -> str:
    """'gdrive:Photos' → 'gdrive-crypt:Photos' (same layout inside the encrypted folder); keeps an 'rclone:' prefix."""
    pre = "rclone:" if spec.startswith("rclone:") else ""
    s = spec[len(pre):]
    return f"{pre}{crypt}:{s.split(':', 1)[1].lstrip('/')}"


def dest_kind_label(loc: str) -> tuple[str, bool]:
    """What a backup destination is, in words, and whether it can be reached right now (cheap checks only)."""
    s = loc[len("rclone:"):] if loc.startswith("rclone:") else loc
    if s.startswith(("/", "~")):
        p = os.path.expanduser(s)
        ok = os.path.exists(p)
        ext = p.startswith(("/media/", "/run/media/", "/mnt/"))
        return ("💽 USB / external drive" if ext else "💽 this computer's disk") + ("" if ok else " — not connected"), ok
    if s.startswith(("sftp:", "ssh://", "rest:")) or is_ssh_location(s):
        return "🖥 a server", True
    if ":" in s:
        name = s.split(":", 1)[0]
        return f"☁️ {name}" + (" (encrypted)" if remote_type(name) == "crypt" else ""), True
    return "📦 other", True


# --- ⛔ One thing at a time per repository: what is using it right now? ---
def _norm_repo(r: str) -> str:
    r = (r or "").strip().strip("'\"")
    return (os.path.expanduser(r) if r.startswith("~") else r).rstrip("/")


def job_repo_set(state: dict, kind: str, job: dict) -> set[str]:
    if kind == "backrest":
        return {_norm_repo(d.get("uri", "")) for d in [job] + list(job.get("merged_plans") or [])} - {""}
    return {_norm_repo(r["repo"]) for r in restic_repos(job)} - {""}


def repos_of_command(state: dict, cmd: list[str], env: dict | None = None) -> set[str]:
    """Which repositories a command will touch: its -r / RESTIC_REPOSITORY / BORG_REPO, or the job whose
    script it runs."""
    out: set[str] = set()
    text = " ".join(cmd)
    for m in re.finditer(r"(?:RESTIC_REPOSITORY|BORG_REPO)=('[^']*'|\"[^\"]*\"|\S+)", text):
        out.add(_norm_repo(m.group(1)))
    # a Backrest address with a login is named by root's copy of it (RESTIC_REPOSITORY_FILE): that destination
    for m in re.finditer(r"RESTIC_REPOSITORY_FILE=(\S+)", text):
        for plan in state.get("backrest_jobs", []):
            for d in br_dests(plan):
                if br_repo_file(d) and br_repo_file(d) == m.group(1).strip("'\""):
                    out.add(_norm_repo(d["uri"]))
    for i, a in enumerate(cmd[:-1]):
        if a in ("-r", "--repo", "--repository"):
            out.add(_norm_repo(cmd[i + 1]))
    for m in re.finditer(r"(?:^|\s)(?:-r|--repo)\s+('[^']*'|\S+)", text):
        out.add(_norm_repo(m.group(1)))
    for k in ("RESTIC_REPOSITORY", "BORG_REPO"):
        if env and env.get(k) and env.get(k) != os.environ.get(k):
            out.add(_norm_repo(env[k]))
    for kind, job in all_jobs(state):
        if kind not in ("restic", "borg", "kopia", "tar", "backrest"):
            continue
        name = job.get("name", "")
        scripts = ([str(SCRIPTS_DIR / f"restic-backup-{name}.sh")] if kind == "restic" else
                   [str(ROOT_LIB_DIR / f"{br_unit_base(job)}.sh")] if kind == "backrest" else
                   [str(backup_script_path(kind, name))])
        if any(sp in text for sp in scripts):
            out |= job_repo_set(state, kind, job)
    return out - {""}


def _proc_start_epoch(pid: int) -> float:
    try:
        st = Path(f"/proc/{pid}/stat").read_text()
        ticks = int(st.rsplit(")", 1)[1].split()[19])
        btime = next(int(l.split()[1]) for l in Path("/proc/stat").read_text().splitlines() if l.startswith("btime"))
        return btime + ticks / os.sysconf("SC_CLK_TCK")
    except (OSError, ValueError, StopIteration, IndexError):
        return 0.0


def _proc_ancestors(pid: int) -> set[int]:
    out = set()
    for _ in range(30):
        try:
            ppid = int(Path(f"/proc/{pid}/stat").read_text().rsplit(")", 1)[1].split()[1])
        except (OSError, ValueError, IndexError):
            break
        if ppid <= 1:
            break
        out.add(ppid)
        pid = ppid
    return out


def repo_processes(repos: set[str]) -> list[dict]:
    """restic / borg / kopia processes on this computer working on one of these repositories."""
    out = []
    want = {_norm_repo(r) for r in repos}
    for d in Path("/proc").iterdir():
        if not d.name.isdigit():
            continue
        try:
            argv = (d / "cmdline").read_bytes().split(b"\0")
            argv = [a.decode("utf-8", "replace") for a in argv if a]
        except OSError:
            continue
        if not argv:
            continue
        tool = os.path.basename(argv[0])
        if tool.startswith("python") and len(argv) > 1 and os.path.basename(argv[1]) == "borg":
            tool, argv = "borg", argv[1:]
        if tool not in ("restic", "borg", "kopia"):
            continue
        hit = set()
        for i, a in enumerate(argv[:-1]):
            if a in ("-r", "--repo", "--repository"):
                hit.add(_norm_repo(argv[i + 1]))
        for a in argv[1:]:
            if "::" in a:
                hit.add(_norm_repo(a.split("::", 1)[0]))
            elif _norm_repo(a) in want:
                hit.add(_norm_repo(a))
        try:
            env = dict(x.split("=", 1) for x in (d / "environ").read_bytes().decode("utf-8", "replace").split("\0")
                       if "=" in x)
            for k in ("RESTIC_REPOSITORY", "BORG_REPO"):
                if env.get(k):
                    hit.add(_norm_repo(env[k]))
        except OSError:
            pass            # someone else's (root's) process: only its command line is readable
        both = hit & want
        if not both:
            continue
        sub = next((a for a in argv[1:] if not a.startswith("-") and "::" not in a and _norm_repo(a) not in want),
                   "")
        out.append({"pid": int(d.name), "what": f"{tool} {sub}".strip(), "repo": sorted(both)[0],
                    "since": _proc_start_epoch(int(d.name))})
    return out


def repo_activity(state: dict, repos: set[str], skip_task: str = "") -> list[dict]:
    """Everything using these repositories now: backupmanager tasks (any window), timer runs, other processes.
    [{title, since, how, task(dir, meta)|None, pid}]"""
    repos = {_norm_repo(r) for r in repos} - {""}
    if not repos:
        return []
    out, task_pids = [], set()
    for d, m in tasks_running():
        if d == skip_task or not (set(m.get("repos") or []) & repos):
            continue
        out.append({"title": m.get("title", "a task"), "since": m.get("start") or 0, "how": "started from "
                    "backupmanager", "task": (d, m), "pid": TaskProc(d, m.get("start")).pid})
        if out[-1]["pid"]:
            task_pids.add(out[-1]["pid"])
    try:
        for u in running_backup_units(state):
            kind = u.get("kind")
            job = None
            if kind in ("restic", "borg", "kopia", "tar"):
                pool = state.get("restic_jobs", []) if kind == "restic" else state.get("backup_jobs", [])
                job = next((j for j in pool if j.get("name") == u.get("slug")), None)
            elif kind == "restic (root)":
                job, kind = next((j for j in state.get("backrest_jobs", []) if br_unit_base(j) == u.get("slug")),
                                 None), "backrest"
            if job and job_repo_set(state, kind, job) & repos:
                out.append({"title": u["label"], "since": u.get("since") or 0, "how": "started by its timer",
                            "task": None, "unit": u, "pid": None})
    except Exception:  # noqa: BLE001
        pass
    for p in repo_processes(repos):
        if p["pid"] in task_pids or _proc_ancestors(p["pid"]) & task_pids:
            continue
        if any(x.get("unit") for x in out) and p["what"].split()[-1:] == ["backup"]:
            continue        # the timer run already listed
        out.append({"title": f"{p['what']} on {p['repo']}", "since": p["since"], "how": f"process {p['pid']}",
                    "task": None, "pid": p["pid"]})
    return out


def stop_busy(state: dict, items: list[dict], hard: bool = False) -> None:
    """Stop what's using a repository: cleanly (SIGINT, then SIGTERM — restic / borg remove their own lock), or
    hard (SIGKILL — for a job that's stuck and won't stop; its lock stays and has to be broken)."""
    for b in items:
        pid = b.get("pid")
        if not pid and b.get("task"):
            pid = TaskProc(*b["task"][:1], b["task"][1].get("start")).pid
        if b.get("unit") and not pid:
            u = b["unit"]
            _run_quiet((["sudo", "-n", "systemctl"] if u.get("system") else ["systemctl", "--user"]) +
                       (["kill", "-s", "KILL", u["unit"]] if hard else ["stop", u["unit"]]), timeout=60)
            continue
        if not pid:
            continue
        if hard:
            pids = [str(p) for p in process_tree(pid)]
            for p in pids:
                try:
                    os.kill(int(p), signal.SIGKILL)
                except PermissionError:
                    subprocess.run(["sudo", "-n", "kill", "-KILL", p], capture_output=True)
                except ProcessLookupError:
                    pass
        else:
            cancel_process_tree(pid)


def busy_text(items: list[dict]) -> str:
    def ago(t: float) -> str:
        m = max(0, int((time.time() - t) / 60)) if t else 0
        return f"{m // 60}h {m % 60:02d}m" if m >= 60 else f"{m} min"
    return "\n".join(f"• {x['title']} — running {ago(x['since'])} ({x['how']})" for x in items)


