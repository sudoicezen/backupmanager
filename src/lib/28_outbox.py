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


def outbox_bash(kind: str, name: str, source: str, checkin_name: str = "") -> str:
    """Bash for a script root runs: bm_outbox TITLE COLOR DETAIL [ok|fail] leaves a note for your backupmanager
    (a check-in only: an empty TITLE). Written whole (a temporary name first), readable by your group only."""
    q = shlex.quote
    # (checkin_name: what the check-in has always been called — a sync's label, else its name)
    meta = json.dumps({"kind": kind, "job": name, "source": source, "name": checkin_name or name})[1:-1]
    meta_fb = meta.replace("'", "").replace("%", "").replace("\\", "")      # (inside a printf format below)
    return f"""BM_OUTBOX={q(str(outbox_dir()))}   # notes for your backupmanager (it sends them on as you)
bm_outbox() {{   # bm_outbox TITLE COLOR DETAIL [ok|fail]
    [[ -d "$BM_OUTBOX" && ! -L "$BM_OUTBOX" ]] || return 1   # (no outbox yet: not handed over)
    local F="$BM_OUTBOX/$(date +%s%N)-$$-$RANDOM" D
    D=$(printf '%s' "${{3:-}}" | tail -c 4000)
    if command -v python3 >/dev/null 2>&1; then
        python3 -I -c 'import json,sys; a=sys.argv[1:]; d=json.loads(a[4]); d.update(title=a[0], color=a[1], detail=a[2], checkin=a[3], time=a[5]); print(json.dumps(d))' \\
            "${{1:-}}" "${{2:-}}" "$D" "${{4:-}}" {q("{" + meta + "}")} "$(date +%s)" > "$F.tmp" 2>/dev/null || {{ rm -f "$F.tmp"; return 1; }}
    else   # (no python3: the title, colour and check-in only)
        local T="${{1:-}}"; T="${{T//[\\"\\\\]/}}"; T=$(printf '%s' "$T" | tr -d '\\000-\\037')
        printf '{{"title":"%s","color":"%s","checkin":"%s","time":"%s",{meta_fb}}}\\n' "$T" "${{2//[^0-9]/}}" \\
            "${{4//[^a-z]/}}" "$(date +%s)" > "$F.tmp" || return 1
    fi
    chgrp {os.getgid()} "$F.tmp" 2>/dev/null; chmod 640 "$F.tmp" 2>/dev/null
    mv -f "$F.tmp" "$F.json" || return 1
    find "$BM_OUTBOX" -maxdepth 1 -name '*.json' -type f -mtime +{OUTBOX_KEEP_DAYS} -delete 2>/dev/null
    return 0
}}"""


def outbox_units() -> tuple[str, str, str]:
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
           f"ExecStart={system_python()} {ALERT_BIN} deliver-outbox\nTimeoutStartSec=300\n")
    path = (f"[Unit]\nDescription=backupmanager: notes from root's jobs for {name}\n\n"
            f"[Path]\nPathChanged={outbox_dir()}\nUnit={OUTBOX_UNIT}-{os.getuid()}.service\n\n"
            "[Install]\nWantedBy=paths.target\n")
    # notes that arrived at boot or while a delivery ran, and ones that couldn't be sent: tried again
    tmr = (f"[Unit]\nDescription=backupmanager: send on root's notes for {name} (retry)\n\n"
           f"[Timer]\nOnBootSec=2min\nOnUnitActiveSec=15min\nUnit={OUTBOX_UNIT}-{os.getuid()}.service\n\n"
           "[Install]\nWantedBy=timers.target\n")
    return svc, path, tmr


_OUTBOX_READY: list[bool] = []


def install_outbox(force: bool = False) -> tuple[bool, str]:
    """The outbox folder and its units — once per run (needs cached sudo). Called by everything that installs a job
    root runs."""
    if _OUTBOX_READY and not force:
        return True, ""
    install_job_script_copy()
    install_alert_helper()   # the service runs bm-alert.py (backupmanager itself isn't needed for it)
    for cmd in (["sudo", "-n", "install", "-d", "-m", "755", "-o", "root", "-g", "root", str(OUTBOX_BASE)],
                ["sudo", "-n", "install", "-d", "-m", "750", "-o", "root", "-g", str(os.getgid()), str(outbox_dir())]):
        r = subprocess.run(cmd, capture_output=True, text=True)
        if r.returncode != 0:
            return False, f"Couldn't make {cmd[-1]}: {(r.stderr or r.stdout).strip()}"
    base = f"{OUTBOX_UNIT}-{os.getuid()}"
    svc, path, tmr = outbox_units()
    for content, dest in ((svc, Path(f"/etc/systemd/system/{base}.service")),
                          (path, Path(f"/etc/systemd/system/{base}.path")),
                          (tmr, Path(f"/etc/systemd/system/{base}.timer"))):
        ok, err = _sudo_install_file(content, dest, "0644")
        if not ok:
            return False, f"Couldn't install {dest}: {err}"
    subprocess.run(["sudo", "-n", "systemctl", "daemon-reload"], capture_output=True)
    r = subprocess.run(["sudo", "-n", "systemctl", "enable", "--now", f"{base}.path", f"{base}.timer"],
                       capture_output=True, text=True)
    if r.returncode != 0:
        return False, f"Couldn't start {base}.path: {(r.stderr or r.stdout).strip()}"
    _OUTBOX_READY.append(True)
    return True, ""

