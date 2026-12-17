# --- LOCAL OR REMOTE SESSION (shown in the top bar) ---
SSH_SERVER_PROCS = {"sshd", "sshd-session", "sshd-auth", "mosh-server", "dropbear"}


def _ssh_ancestor() -> str:
    """Name of an SSH/mosh server among our parent processes ('' if none). Catches sessions where the
    SSH_* variables are gone: under sudo (env_reset) or in a tmux started over SSH."""
    pid = os.getppid()
    for _ in range(40):
        if pid <= 1:
            break
        try:
            comm = Path(f"/proc/{pid}/comm").read_text().strip()
            if comm in SSH_SERVER_PROCS:
                return comm
            stat = Path(f"/proc/{pid}/stat").read_text()
            pid = int(stat.rsplit(")", 1)[1].split()[1])
        except (OSError, ValueError, IndexError):
            break
    return ""


def primary_ip() -> str:
    """This machine's main IPv4 address (the one used for its default route)."""
    try:
        with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as sk:
            sk.connect(("192.0.2.1", 9))  # TEST-NET address: picks the route, sends nothing
            return sk.getsockname()[0]
    except OSError:
        pass
    rc, out = _run_quiet(["hostname", "-I"], timeout=5)
    return (out.split() or [""])[0]


def session_info() -> dict:
    """{'remote', 'host', 'ip' (address you connected to), 'client' (where you connected from), 'via'}."""
    host = socket.gethostname()
    conn = os.environ.get("SSH_CONNECTION", "").split()
    if len(conn) >= 3:
        return {"remote": True, "host": host, "ip": conn[2], "client": conn[0], "via": "ssh"}
    via = _ssh_ancestor()
    if via or os.environ.get("SSH_CLIENT") or os.environ.get("SSH_TTY"):
        client = (os.environ.get("SSH_CLIENT", "").split() or [""])[0]
        return {"remote": True, "host": host, "ip": primary_ip(), "client": client,
                "via": "mosh" if via == "mosh-server" else "ssh"}
    return {"remote": False, "host": host, "ip": primary_ip(), "client": "", "via": ""}


def session_badge_text(info: dict) -> str:
    if info["remote"]:
        return f"📡 REMOTE · {info['host']}" + (f" · {info['ip']}" if info["ip"] else "")
    return f"💻 LOCAL · {info['host']}"


def session_summary(info: dict) -> str:
    if info["remote"]:
        return (f"Remote session ({info['via']}) on {info['host']}" + (f" ({info['ip']})" if info["ip"] else "")
                + (f", connected from {info['client']}" if info["client"] else ""))
    return f"Local session on {info['host']}" + (f" ({info['ip']})" if info["ip"] else "")


def platform_summary() -> str:
    pm_name, _ = detect_package_manager()
    return f"{distro_name()} ({DISTRO_FAMILY_LABELS[distro_family()]}, {pm_name or 'no known package manager'})"


def short_tool_label(cat_label: str, label: str) -> str:
    """'Rclone: Systemd Mounts' under the Rclone category reads better as 'Systemd Mounts'."""
    return label[len(cat_label) + 2:] if label.startswith(f"{cat_label}: ") else label


NAV_MENU_BUTTON = "≡ Menu  (m)"
# The top bar is one row of boxes on the same terminal lines: one character that this program and the terminal
# measure differently (a symbol made "emoji" by U+FE0F, or one a newer Unicode made wide, like ☰) shifts the rest of
# that line by a cell — the boxes' middle rows then stick out on one side and leave a notch on the other. So the top
# bar only uses plain characters and emoji that are wide everywhere.


# Restic's own progress line: "[0:05] 12.34%  45 files 1.2 GiB, total 1000 files 2.3 GiB, 0 errors ETA 0:35"
RESTIC_PROGRESS_RE = re.compile(r"^\[(\d+:)?\d+:\d+\]\s+(\d{1,3}(?:\.\d+)?)%")
ANY_PERCENT_RE = re.compile(r"\((\d{1,3}(?:\.\d+)?)%\)|\b(\d{1,3}(?:\.\d+)?)%")


def progress_percent(lines: list[str]) -> float | None:
    """The latest percentage in a backup's output, if it reports one."""
    for line in reversed(lines[-40:]):
        m = RESTIC_PROGRESS_RE.match(line.strip())
        if m:
            return float(m.group(2))
        m = ANY_PERCENT_RE.search(line)
        if m and ("ETA" in line or "estimated" in line or "%)" in line):
            return float(m.group(1) or m.group(2))
    return None


def newest_log_since(log_dir: Path, slug: str, since: float) -> Path | None:
    try:
        logs = [p for p in log_dir.glob(f"{slug}-*.log") if p.stat().st_mtime >= since - 2]
    except OSError:
        return None
    return max(logs, key=lambda p: p.stat().st_mtime) if logs else None


def process_tree(pid: int) -> list[int]:
    """pid and all its descendants (children first), from /proc."""
    children: dict[int, list[int]] = {}
    for d in os.listdir("/proc"):
        if not d.isdecimal():
            continue
        try:
            with open(f"/proc/{d}/stat") as fh:
                ppid = int(fh.read().rsplit(")", 1)[1].split()[1])
        except (OSError, ValueError, IndexError):
            continue
        children.setdefault(ppid, []).append(int(d))
    out: list[int] = []

    def walk(p: int) -> None:
        for c in children.get(p, []):
            walk(c)
        out.append(p)

    walk(pid)
    return out


# --- Long jobs that outlive the window: backups, restores, repairs, checks, prunes ---
# Each runs as its own systemd unit (user, or system for sudo jobs) with a log file, so closing backupmanager
# doesn't stop it and any copy of backupmanager — this one later, or one opened over SSH — can watch it.
TASKS_DIR = CONFIG_DIR / "tasks"
_USER_SYSTEMD_OK: bool | None = None


def _user_systemd_ok() -> bool:
    global _USER_SYSTEMD_OK
    if _USER_SYSTEMD_OK is None:
        _USER_SYSTEMD_OK = bool(shutil.which("systemd-run")) and \
            _run_quiet(["systemctl", "--user", "show-environment"], timeout=10)[0] == 0
    return _USER_SYSTEMD_OK


def task_start(title: str, cmd: list[str], env: dict, meta: dict) -> str | None:
    """Start cmd detached; returns its task folder (None = couldn't — the caller runs it the old way)."""
    sudo = cmd[:2] == ["sudo", "-n"]
    if sudo and not shutil.which("systemd-run"):
        return None
    if not sudo and any(a == "sudo" or "sudo -n " in a for a in cmd):
        return None   # sudo inside the command only works from this terminal (sudo remembers the password per tty)
    tid = f"{time.strftime('%Y%m%d-%H%M%S')}-{secrets.token_hex(3)}"
    d = TASKS_DIR / tid
    try:
        d.mkdir(parents=True, mode=0o700)
        os.chmod(TASKS_DIR, 0o700)
        inner = cmd[2:] if sudo else cmd
        q = shlex.quote
        if not sudo:   # sudo resets the environment anyway; the command carries what it needs (env X=Y …)
            fd = os.open(d / "env", os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
            with os.fdopen(fd, "w") as fh:
                for k, v in env.items():
                    if re.match(r"^[A-Za-z_][A-Za-z0-9_]*$", k) and k not in ("PWD", "OLDPWD", "SHLVL", "_"):
                        fh.write(f"export {k}={q(v)}\n")
        if sudo:
            # root's task: its script is handed to systemd-run itself (a file in your folder could be changed
            # before root runs it), and everything it writes into your task folder — log, pid, exit code — is
            # written as you (a link put there can't aim root's writes at another file)
            as_you = f"setpriv --reuid={os.getuid()} --regid={os.getgid()} --clear-groups --"
            root_script = (
                f"D={q(str(d))}\n"
                f"echo $$ | {as_you} sh -c 'cat > \"$1\"' sh \"$D/pid\"\n"
                f"{{ cat /proc/sys/kernel/random/boot_id; cut -d' ' -f22 /proc/$$/stat; }} 2>/dev/null | {as_you} sh -c 'cat > \"$1\"' sh \"$D/who\"\n"
                f"cd {q(str(HOME))} 2>/dev/null\n"
                # (the log writer ignores Stop's signals: the job finishes its clean-up and its last lines reach the log)
                f"{{ {shlex.join(inner)}; }} 2>&1 </dev/null | {as_you} sh -c 'trap \"\" INT TERM; cat >> \"$1\"' sh \"$D/log\"\n"
                "RC=${PIPESTATUS[0]}\n"
                f"echo $RC | {as_you} sh -c 'cat > \"$1.tmp\" && mv -f \"$1.tmp\" \"$1\"' sh \"$D/rc\"\n")
        else:
            (d / "run.sh").write_text(
                "#!/bin/bash\n# backupmanager task — " + title.replace("\n", " ") + "\n"
                f"D={q(str(d))}\n"
                'if [ -f "$D/env" ]; then . "$D/env"; rm -f "$D/env"; fi\n'
                'echo $$ > "$D/pid"; { cat /proc/sys/kernel/random/boot_id; cut -d" " -f22 /proc/$$/stat; } > "$D/who" 2>/dev/null\n'
                f"cd {q(str(HOME))} 2>/dev/null\n"
                f'{shlex.join(inner)} >>"$D/log" 2>&1 </dev/null\n'
                'RC=$?\necho $RC > "$D/rc.tmp" && mv -f "$D/rc.tmp" "$D/rc"\n')
        unit = f"bm-task-{tid}"
        meta = {**meta, "title": title, "start": time.time(), "unit": unit, "sudo": sudo, "id": tid,
                "host_pid": os.getpid()}
        (d / "meta.json").write_text(json.dumps(meta, default=str))
        run_sh = str(d / "run.sh")
        if sudo:
            rc, out = _run_quiet(["sudo", "-n", "systemd-run", "--quiet", "--collect", f"--unit={unit}",
                                  # (systemd expands $… in a unit's arguments: $$ hands bash a plain $)
                                  f"--description=backupmanager: {title[:120]}", "/bin/bash", "-c",
                                  root_script.replace("$", "$$")],
                                 timeout=30)
        elif _user_systemd_ok():
            rc, out = _run_quiet(["systemd-run", "--user", "--quiet", "--collect", f"--unit={unit}",
                                  f"--description=backupmanager: {title[:120]}", "/bin/bash", run_sh], timeout=30)
        else:   # no user systemd (e.g. some SSH sessions): its own session, so closing the terminal doesn't stop it
            meta["unit"] = ""
            (d / "meta.json").write_text(json.dumps(meta, default=str))
            subprocess.Popen(["/bin/bash", run_sh], stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL,
                             stderr=subprocess.DEVNULL, start_new_session=True)
            rc = 0
        if rc != 0:
            shutil.rmtree(d, ignore_errors=True)
            return None
        return str(d)
    except OSError:
        shutil.rmtree(d, ignore_errors=True)
        return None


def task_register(title: str, meta: dict) -> str:
    """A job that has to stay attached to this window (sudo inside a script): still listed, with a log, so
    other copies of backupmanager can see it and watch it (it stops if this window closes)."""
    tid = f"{time.strftime('%Y%m%d-%H%M%S')}-{secrets.token_hex(3)}"
    d = TASKS_DIR / tid
    try:
        d.mkdir(parents=True, mode=0o700)
        (d / "meta.json").write_text(json.dumps({**meta, "title": title, "start": time.time(), "unit": "",
                                                 "sudo": False, "id": tid, "attached": True,
                                                 "host_pid": os.getpid()}, default=str))
        return str(d)
    except OSError:
        return ""


def task_meta(d: str | Path) -> dict:
    try:
        return json.loads((Path(d) / "meta.json").read_text())
    except (OSError, ValueError):
        return {}


class TaskProc:
    """Looks like an asyncio process for the progress window, but watches a detached task's folder."""

    def __init__(self, d: str, start: float | None = None):
        self.dir = Path(d)
        self.start = start or task_meta(d).get("start") or time.time()
        self._rc: int | None = None

    @property
    def pid(self) -> int | None:
        try:
            return int((self.dir / "pid").read_text().strip())
        except (OSError, ValueError):
            return None

    def _same(self, pid: int) -> bool:
        """Is that still this task's process? After a restart its number can belong to something else: the task then "ran" for ever,
        and Stop ended that program. (A task of an older version says nothing about it.)"""
        try:
            boot, start = (self.dir / "who").read_text().split()[:2]
        except (OSError, ValueError):
            return True
        try:
            if Path("/proc/sys/kernel/random/boot_id").read_text().strip() != boot:
                return False
            return Path(f"/proc/{pid}/stat").read_text().rsplit(")", 1)[1].split()[19] == start
        except (OSError, IndexError):
            return True

    def _read_rc(self) -> int | None:
        try:
            return int((self.dir / "rc").read_text().strip())
        except (OSError, ValueError):
            return None

    @property
    def returncode(self) -> int | None:
        if self._rc is not None:
            return self._rc
        rc = self._read_rc()
        if rc is not None:
            self._rc = rc
            return rc
        pid = self.pid
        if pid is None:
            if time.time() - self.start > 120:
                self._rc = 127    # never started
            return self._rc
        try:
            if not self._same(pid):
                raise ProcessLookupError
            os.kill(pid, 0)
        except ProcessLookupError:
            time.sleep(0.3)
            self._rc = self._read_rc()
            if self._rc is None:
                self._rc = 130    # stopped (cancelled, killed, or the computer restarted)
        except PermissionError:
            pass                  # a root task that's still running
        return self._rc

    async def wait(self) -> int:
        while self.returncode is None:
            await asyncio.sleep(1)
        return self._rc  # type: ignore[return-value]


def tasks_running() -> list[tuple[str, dict]]:
    """Detached tasks still going (started by any copy of backupmanager), newest first."""
    out = []
    if not TASKS_DIR.is_dir():
        return out
    for d in sorted(TASKS_DIR.iterdir(), reverse=True):
        m = task_meta(d)
        if m and TaskProc(str(d), m.get("start")).returncode is None:
            out.append((str(d), m))
    return out


def tasks_cleanup(days: int = 14) -> None:
    if not TASKS_DIR.is_dir():
        return
    restore_unfinished([])      # (a restore that ended well on its own: its task says so, and goes here)
    for d in TASKS_DIR.iterdir():
        try:
            age = time.time() - d.stat().st_mtime
            if not (d / "meta.json").exists():
                if age > 86400:
                    shutil.rmtree(d, ignore_errors=True)
            elif age > days * 86400 and TaskProc(str(d)).returncode is not None:
                shutil.rmtree(d, ignore_errors=True)
        except OSError:
            continue


def _proc_name_parent(pid: int) -> tuple[str, int]:
    """(program name, parent's pid) of a running process; ("", 0) when it's gone or only waits to be cleared away."""
    try:
        with open(f"/proc/{pid}/stat", errors="replace") as fh:
            head, rest = fh.read().rsplit(")", 1)
        f = rest.split()
        return ("", 0) if f[0] in ("Z", "X") else (head.split("(", 1)[1], int(f[1]))
    except (OSError, ValueError, IndexError):
        return "", 0


def engine_helpers(pids: list[int]) -> dict[int, tuple[str, int]]:
    """Of these processes, what a restic or borg started to reach its repository (rclone, ssh, and what those started
    themselves: ssh's jump host or proxy command): {pid: (its name, the engine's pid)}. A sync's own rclone isn't one."""
    out = {}
    procs = {p: _proc_name_parent(p) for p in pids}
    for p, (name, parent) in procs.items():
        if not name or name in ("restic", "borg"):
            continue
        seen = {p}
        while parent in procs and parent not in seen:
            if procs[parent][0] in ("restic", "borg"):
                out[p] = (name, parent)
                break
            seen.add(parent)
            parent = procs[parent][1]
    return out


def cancel_process_tree(pid: int) -> None:
    """Stop a running backup: SIGINT then SIGTERM to the whole tree (restic, borg… clean up their locks on
    either). Processes running as root (sudo jobs) are signalled through sudo. The rclone / ssh a restic or borg talks
    through is left alone at first: without it they can't remove their lock. It ends with them."""
    tree = process_tree(pid)
    helpers = engine_helpers(tree)
    for sig in (signal.SIGINT, signal.SIGTERM):
        need_sudo = []
        if sig == signal.SIGINT:
            targets = [p for p in tree if p not in helpers]
        else:      # (what's left - also a helper whose restic / borg is gone, so no longer in the tree)
            targets = process_tree(pid)
            targets += [p for p, (name, _e) in helpers.items() if p not in targets and _proc_name_parent(p)[0] == name]
        for p in targets:
            try:
                os.kill(p, sig)
            except PermissionError:
                need_sudo.append(str(p))
            except ProcessLookupError:
                pass
        if need_sudo:
            subprocess.run(["sudo", "-n", "kill", f"-{sig.name[3:]}", *need_sudo], capture_output=True)
        time.sleep(2)
        if sig == signal.SIGINT:      # (removing a lock far away takes a moment)
            end = time.monotonic() + 8
            while time.monotonic() < end and any(_proc_name_parent(e)[0] in ("restic", "borg")
                                                 for _n, e in helpers.values()):
                time.sleep(0.2)


def progress_detail(lines: list[str]) -> str:
    """The useful part of the last restic progress line: '45 files 1.2 GiB, total 1000 files 2.3 GiB, ETA 0:35'."""
    for ln in reversed(lines[-20:]):
        m = RESTIC_PROGRESS_RE.match(ln.strip())
        if m:
            rest = re.sub(r"^\[[^\]]*\]\s*[\d.]+%\s*", "", ln.strip())
            return rest[:110]
    return ""


def _unit_start_epoch(unit: str, system: bool) -> float | None:
    """When a running service started (from systemd's monotonic start time)."""
    cmd = ["systemctl"] + ([] if system else ["--user"]) + ["show", unit, "-p", "ExecMainStartTimestampMonotonic",
                                                            "--value"]
    rc, out = _run_quiet(cmd, timeout=10)
    try:
        mono = int(out.strip()) / 1e6
        with open("/proc/uptime") as fh:
            up = float(fh.read().split()[0])
        return time.time() - (up - mono) if mono else None
    except (ValueError, OSError):
        return None


_RUNNING_CACHE: dict = {"t": 0.0, "v": None}
_RUNNING_LOCK = threading.Lock()


def running_backup_units(state: dict, max_age: float = 3.0) -> list[dict]:
    """Backups that systemd is running right now (started by their timer or by hand outside this window). The answer
    is shared for a few seconds: the top bar's badge, Home and the backup pages each polled it on their own — two
    systemctl runs each, every 2–4 seconds, on every page (max_age=0: look now)."""
    with _RUNNING_LOCK:
        if _RUNNING_CACHE["v"] is not None and time.time() - _RUNNING_CACHE["t"] < max_age:
            return [dict(x) for x in _RUNNING_CACHE["v"]]
    found = _running_backup_units(state)
    with _RUNNING_LOCK:
        _RUNNING_CACHE.update(t=time.time(), v=found)
    return [dict(x) for x in found]


def _sync_unit_item(state: dict, sid: str) -> dict:
    """A sync systemd is running (its timer, or ▶ from another window) — shown with backups (the owner, 2026-12-14)."""
    job = next((j for j in state.get("syncs", []) if str(j.get("id")) == sid), None)
    label = (job.get("label") or sid) if job else sid
    return {"kind": "sync", "label": f"sync '{label}'", "slug": "", "log_dir": None, "restic": False,
            "sync_id": sid, "tool": (job or {}).get("tool", "rclone")}


def sync_live(state: dict, sid: str, procs: list[dict] | None = None) -> dict | None:
    """The live numbers of a running sync (rclone's own stats, as it reports them while it runs — your own syncs: a
    root sync's stats login is root's, never read). {pct, progress, speed, eta, activity} or None."""
    job = next((j for j in state.get("syncs", []) if str(j.get("id")) == sid), None)
    if not job:
        return None
    try:
        procs = get_active_sync_jobs() if procs is None else procs
    except Exception:  # noqa: BLE001
        return None
    norm = lambda p: os.path.expanduser(str(p or "")).rstrip("/")  # noqa: E731
    dests = {norm(d) for d in (sync_dests(job) or [])}
    # (the exact pair its script passes rclone: two syncs from one folder never swap numbers — or a Stop)
    hits = [p for p in procs if norm(p.get("source")) == norm(job.get("source")) and norm(p.get("dest")) in dests]
    return hits[0] if hits else None


def sync_live_text(live: dict | None, tool: str = "rclone") -> tuple[float | None, str]:
    """(percent, one line) for a running sync — what the progress window and Home show."""
    if live and not live.get("rc_ok") and live.get("uid") not in (None, os.getuid()):
        live = None          # (root's run: its numbers' login is root's)
    elif live and not live.get("rc_ok"):
        return None, "starting — counting what to copy…"
    if not live:
        return None, ("running — rsync doesn't report its progress while it runs; its log lists every file when it "
                      "ends" if tool == "rsync" else "running — its numbers aren't readable yet (a sync run as root "
                      "keeps them to itself; its log has them when it ends)")
    bits = [live.get("progress") or "", live.get("speed") or "", ("ETA " + live["eta"]) if live.get("eta")
            not in (None, "-", "") else ""]
    return live.get("pct"), " · ".join(b.strip() for b in bits if b and b.strip() not in ("-",))


def _running_backup_units(state: dict) -> list[dict]:
    found: list[dict] = []
    for system in (False, True):
        cmd = ["systemctl"] + ([] if system else ["--user"]) + ["list-units", "--type=service", "--no-legend",
                                                                "--plain", "--state=activating"]
        rc, out = _run_quiet(cmd, timeout=15)
        if rc != 0:
            continue
        for line in out.splitlines():
            unit = line.split()[0] if line.split() else ""
            name = unit[:-8] if unit.endswith(".service") else unit
            item = None
            if not system:
                m = re.match(r"^(restic|borg|kopia|tar)-backup-(.+)$", name)
                if m:
                    eng, slug = m.groups()
                    item = {"kind": eng, "label": f"{eng} job '{slug}'", "slug": slug,
                            "log_dir": RESTIC_LOGS_DIR if eng == "restic" else backup_logs_dir(eng),
                            "restic": eng == "restic"}
                elif name.startswith("rclone-sync-"):
                    item = _sync_unit_item(state, name[12:])
                elif name.startswith("backupmanager-sync-"):   # (a sync's timer run — named so since .229)
                    item = _sync_unit_item(state, name[19:])
                elif name.startswith("backupmanager-cfgbak-"):
                    item = {"kind": "config", "label": f"config backup '{name[21:]}'", "slug": "", "log_dir": None,
                            "restic": False}
            else:
                if name.startswith("backupmanager-backrest-"):
                    job = next((j for j in state.get("backrest_jobs", []) if br_unit_base(j) == name), None)
                    item = {"kind": "restic (root)", "label": f"restic plan '{job['plan_id'] if job else name[23:]}' "
                                                              f"⟵ Backrest", "slug": name, "log_dir": BR_LOG_DIR,
                            "restic": True}
                elif name.startswith("rclone-sync-"):     # (a sync you chose to run as root)
                    item = _sync_unit_item(state, name[12:])
                elif name.startswith("backupmanager-sync-"):   # (a root sync's timer run)
                    item = _sync_unit_item(state, name[19:])
                elif name.startswith("backupmanager-snap-"):
                    item = {"kind": "snapshot", "label": f"snapshot schedule '{name[19:]}'", "slug": "",
                            "log_dir": None, "restic": False}
            if item:
                item.update(unit=unit, system=system, since=_unit_start_epoch(unit, system), source="timer")
                found.append(item)
    return found


