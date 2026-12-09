# --- 📮 OUTBOX: what root's jobs have to say, sent on by you ---
# Jobs that run as root (Backrest plans, their checks and drills, root-scheduled syncs, replication, disk health)
# never read your settings or run anything of yours. They drop a short note into a root-owned folder that only your
# user can read; a small service that runs as you (started the moment a note arrives) sends it on — to Discord and
# the other services, as the job's alert setting says — and does the check-in. Webhook addresses and tokens never
# leave your user, and root never touches your home folder.
OUTBOX_BASE = Path("/var/lib/backupmanager/outbox")
OUTBOX_SEEN = CONFIG_DIR / "outbox-seen.json"
OUTBOX_UNIT = "backupmanager-outbox"
OUTBOX_KEEP_DAYS = 14          # root removes notes older than this
OUTBOX_GIVE_UP = 2 * 86400     # a note that can't be sent for this long is dropped (and said so in the activity log)


def outbox_dir() -> Path:
    return OUTBOX_BASE / str(os.getuid())


def outbox_bash(kind: str, name: str, source: str) -> str:
    """Bash for a script root runs: bm_outbox TITLE COLOR DETAIL [ok|fail] leaves a note for your backupmanager
    (a check-in only: an empty TITLE). Written whole (a temporary name first), readable by your group only."""
    q = shlex.quote
    meta = json.dumps({"kind": kind, "job": name, "source": source})[1:-1]   # "kind": …, "job": …, "source": …
    meta_fb = meta.replace("'", "").replace("%", "").replace("\\", "")      # (inside a printf format below)
    return f"""BM_OUTBOX={q(str(outbox_dir()))}   # notes for your backupmanager (it sends them on as you)
bm_outbox() {{   # bm_outbox TITLE COLOR DETAIL [ok|fail]
    [[ -d "$BM_OUTBOX" && ! -L "$BM_OUTBOX" ]] || return 0
    local F="$BM_OUTBOX/$(date +%s%N)-$$-$RANDOM" D
    D=$(printf '%s' "${{3:-}}" | tail -c 4000)
    if command -v python3 >/dev/null 2>&1; then
        python3 -I -c 'import json,sys; a=sys.argv[1:]; d=json.loads(a[4]); d.update(title=a[0], color=a[1], detail=a[2], checkin=a[3], time=a[5]); print(json.dumps(d))' \\
            "${{1:-}}" "${{2:-}}" "$D" "${{4:-}}" {q("{" + meta + "}")} "$(date +%s)" > "$F.tmp" 2>/dev/null || {{ rm -f "$F.tmp"; return 0; }}
    else   # (no python3: the title, colour and check-in only)
        local T="${{1:-}}"; T="${{T//[\\"\\\\]/}}"; T=$(printf '%s' "$T" | tr -d '\\000-\\037')
        printf '{{"title":"%s","color":"%s","checkin":"%s","time":"%s",{meta_fb}}}\\n' "$T" "${{2//[^0-9]/}}" \\
            "${{4//[^a-z]/}}" "$(date +%s)" > "$F.tmp" || return 0
    fi
    chgrp {os.getgid()} "$F.tmp" 2>/dev/null; chmod 640 "$F.tmp" 2>/dev/null
    mv -f "$F.tmp" "$F.json"
    find "$BM_OUTBOX" -maxdepth 1 -name '*.json' -type f -mtime +{OUTBOX_KEEP_DAYS} -delete 2>/dev/null
    return 0
}}"""


def outbox_units() -> tuple[str, str]:
    """The service that sends the notes on — it runs as you (User=), so it may use your settings and your copy of
    backupmanager — and the path unit that starts it whenever a note arrives."""
    import pwd
    try:
        pw = pwd.getpwuid(os.getuid())
        name, home = pw.pw_name, pw.pw_dir
    except KeyError:
        name, home = getpass_user(), str(HOME)
    py = str(VENV_PYTHON) if VENV_PYTHON.exists() else (shutil.which("python3") or "/usr/bin/python3")
    svc = (f"[Unit]\nDescription=backupmanager: send on what root's jobs reported (runs as {name})\n\n"
           f"[Service]\nType=oneshot\nUser={os.getuid()}\nGroup={os.getgid()}\nEnvironment=HOME={home}\n"
           f"ExecStart={py} {CFGBAK_JOB_BIN} --deliver-outbox\nTimeoutStartSec=300\n")
    path = (f"[Unit]\nDescription=backupmanager: notes from root's jobs for {name}\n\n"
            f"[Path]\nPathChanged={outbox_dir()}\nUnit={OUTBOX_UNIT}-{os.getuid()}.service\n\n"
            "[Install]\nWantedBy=paths.target\n")
    return svc, path


_OUTBOX_READY: list[bool] = []


def install_outbox(force: bool = False) -> tuple[bool, str]:
    """The outbox folder and its units — once per run (needs cached sudo). Called by everything that installs a job
    root runs."""
    if _OUTBOX_READY and not force:
        return True, ""
    install_job_script_copy()   # the service runs this copy
    for cmd in (["sudo", "-n", "install", "-d", "-m", "755", "-o", "root", "-g", "root", str(OUTBOX_BASE)],
                ["sudo", "-n", "install", "-d", "-m", "750", "-o", "root", "-g", str(os.getgid()), str(outbox_dir())]):
        r = subprocess.run(cmd, capture_output=True, text=True)
        if r.returncode != 0:
            return False, f"Couldn't make {cmd[-1]}: {(r.stderr or r.stdout).strip()}"
    base = f"{OUTBOX_UNIT}-{os.getuid()}"
    svc, path = outbox_units()
    for content, dest in ((svc, Path(f"/etc/systemd/system/{base}.service")),
                          (path, Path(f"/etc/systemd/system/{base}.path"))):
        ok, err = _sudo_install_file(content, dest, "0644")
        if not ok:
            return False, f"Couldn't install {dest}: {err}"
    subprocess.run(["sudo", "-n", "systemctl", "daemon-reload"], capture_output=True)
    r = subprocess.run(["sudo", "-n", "systemctl", "enable", "--now", f"{base}.path"], capture_output=True, text=True)
    if r.returncode != 0:
        return False, f"Couldn't start {base}.path: {(r.stderr or r.stdout).strip()}"
    _OUTBOX_READY.append(True)
    return True, ""


def _outbox_job(state: dict, kind: str, name: str) -> dict | None:
    if kind == "sync":
        return next((j for j in state.get("syncs", []) if j.get("id") == name), None)
    if kind == "replication":
        return next((j for j in state.get("replications", []) if j.get("name") == name), None)
    if kind in ("backrest", "check", "drill"):
        for plan in state.get("backrest_jobs", []):
            if plan.get("name") == name or any(d.get("name") == name for d in plan.get("merged_plans") or []):
                return plan
    return None


def _color_level(color: int) -> str:
    return "success" if color == COLOR_OK else ("warning" if color in (15105570, 16753920, 16776960) else "error")


def deliver_outbox_note(state: dict, note: dict) -> bool:
    """Send one note on. True = done with it (sent, or nothing to send to)."""
    job = _outbox_job(state, str(note.get("kind", "")), str(note.get("job", "")))
    host = socket.gethostname()
    if note.get("checkin") in ("ok", "fail"):
        checkin_send(note["checkin"], str(note.get("source") or "job"), str(note.get("job") or ""))
    title = str(note.get("title") or "")
    if not title or (job or {}).get("alert") == "off":
        return True
    try:
        color = int(note.get("color") or 15158332)
    except (TypeError, ValueError):
        color = 15158332
    ok = color == COLOR_OK
    hook = job_webhook(state, job) if job is not None else default_webhook(state)
    if _color_level(color) not in (notify_cfg(state).get("discord_levels") or ["error", "warning", "success"]):
        hook = ""
    rep: dict = {}
    errors = send_notifications(state, title, str(note.get("detail") or ""), ok=ok, is_success_event=ok,
                                source=str(note.get("source") or "backupmanager"),
                                detail=f"{note.get('job') or host} on {host}", report=rep, webhook=hook or "",
                                color=color, extras=job_extras(state, job) if job is not None else True)
    return bool(rep.get("sent")) or not errors


def deliver_outbox(state: dict) -> int:
    """Send on every note not sent yet (--deliver-outbox: the service that runs as you). Returns how many were
    sent. Notes stay in root's folder (you can't remove them): what's been sent is remembered here."""
    try:
        files = sorted(p for p in outbox_dir().glob("*.json") if p.is_file())
    except OSError:
        return 0
    try:
        seen = json.loads(OUTBOX_SEEN.read_text())
    except (OSError, ValueError):
        seen = {}
    now, n = time.time(), 0
    for f in files:
        if f.name in seen:
            continue
        try:
            note = json.loads(f.read_text()[:20000])
        except (OSError, ValueError):
            seen[f.name] = now   # unreadable or half-written by an older version: skipped
            continue
        if not isinstance(note, dict):
            seen[f.name] = now
            continue
        try:
            done = deliver_outbox_note(state, note)
        except Exception:  # noqa: BLE001
            done = False
        if done:
            seen[f.name] = now
            n += 1
        elif now - f.stat().st_mtime > OUTBOX_GIVE_UP:
            seen[f.name] = now
            log_activity("Alerts", f"Couldn't send an alert for two days — dropped: {str(note.get('title'))[:120]}")
    names = {f.name for f in files}
    seen = {k: v for k, v in seen.items() if k in names}   # root removed the old notes: forget them too
    try:
        CONFIG_DIR.mkdir(parents=True, exist_ok=True)
        fd, tmp = tempfile.mkstemp(dir=str(CONFIG_DIR), prefix=".outbox-seen-")
        with os.fdopen(fd, "w") as fh:
            json.dump(seen, fh)
        os.replace(tmp, OUTBOX_SEEN)
    except OSError:
        pass
    return n
