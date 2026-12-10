# =========================================================================================
# --- NOTIFICATIONS (Discord, ntfy, Gotify, email), BACKUP HEALTH, REPOSITORY SIZES ---
# =========================================================================================
NOTIFY_SECRETS = CONFIG_DIR / "notify-secrets.json"
NOTIFY_DEFAULTS = {"ntfy_url": "", "gotify_url": "", "email_to": "", "email_from": "", "smtp_host": "",
                   "smtp_port": 587, "smtp_user": "", "smtp_security": "starttls", "on_success": False,
                   "digest": True, "digest_day": "Mon", "stale_alerts": True, "stale_days": 2,
                   "discord_levels": ["error", "warning", "success"], "anomaly_alerts": True, "anomaly_factor": 5}
COLOR_OK = 3066993
DISCORD_LEVELS_FILE = CONFIG_DIR / "discord-levels"   # read by the backup scripts at run time; absent = send all
DISCORD_LEVELS = ("error", "warning", "success")


def discord_levels_bash(color_var: str) -> str:
    """Bash for a notify function: return early when this kind of message is switched off for Discord."""
    f = shlex.quote(str(DISCORD_LEVELS_FILE))
    return (f'case "{color_var}" in 3066993) _LVL=success ;; 15105570|16753920|16776960) _LVL=warning ;; '
            f'*) _LVL=error ;; esac\n'
            f'    if [ -f {f} ] && ! grep -qw "$_LVL" {f}; then return 0; fi   # discord-levels')


def write_discord_levels(levels: list[str]) -> None:
    DISCORD_LEVELS_FILE.parent.mkdir(parents=True, exist_ok=True)
    DISCORD_LEVELS_FILE.write_text(" ".join(levels) + "\n")
    DISCORD_LEVELS_FILE.chmod(0o644)


def add_discord_levels_to_scripts() -> int:
    """Existing user scripts: honour the Discord message-type setting."""
    n = 0
    old = '    [[ -z "$DISCORD_WEBHOOK" ]] && return\n'
    for f in SCRIPTS_DIR.glob("*.sh"):
        try:
            t = f.read_text()
        except OSError:
            continue
        if "discord-levels" in t or "notify_discord() {" not in t or old not in t:
            continue
        i = t.index("notify_discord() {")
        j = t.index(old, i) + len(old)
        f.write_text(t[:j] + "    " + discord_levels_bash("$COLOR") + "\n" + t[j:])
        gen_rehash(f, t)
        n += 1
    return n


def regenerate_br_scripts_for_levels(state: dict) -> int:
    """Backrest plan scripts from before message types: rebuild them (needs cached sudo)."""
    n = 0
    for job in state.get("backrest_jobs", []):
        rc, t = _run_quiet(["sudo", "-n", "cat", str(ROOT_LIB_DIR / f"{br_unit_base(job)}.sh")], timeout=10)
        if rc == 0 and ("bm-stale-unlock" not in t or "bm-dest-results" not in t or "bm_outbox" not in t):
            ok, _m = install_br_job(job, None)
            n += ok
    return n


def notify_cfg(state: dict) -> dict:
    return {**NOTIFY_DEFAULTS, **(state.get("notify") or {})}


# Every alert says which part of backupmanager sent it: Discord shows it as the sender name ("backupmanager · Sync")
# plus a header line (job and computer); email / ntfy / Gotify put it in front of the subject.
BM_TAG_FN = r"""bm_tag() {   # adds which system sent the alert (Discord sender name + header line)
    command -v python3 >/dev/null 2>&1 || { printf '%s' "$1"; return; }
    python3 -c 'import json,sys
try:
    p = json.loads(sys.argv[1])
except Exception:
    print(sys.argv[1]); sys.exit()
src, det = sys.argv[2], sys.argv[3]
p["username"] = ("backupmanager · " + src)[:80]
for e in p.get("embeds") or []:
    e["author"] = {"name": (src + (" · " + det if det else ""))[:250]}
print(json.dumps(p))' "$1" "${BM_SOURCE:-backupmanager}" "${BM_DETAIL:-}" 2>/dev/null || printf '%s' "$1"
}"""


def bm_tag_bash(source: str, detail: str) -> str:
    """The lines a generated script needs so its alerts carry their source."""
    return (f'BM_SOURCE="{_bash_dq(source)}"\nBM_DETAIL="{_bash_dq(detail)} on $(hostname)"\n' + BM_TAG_FN + "\n")


def tag_payload(payload: dict, source: str, detail: str = "") -> dict:
    payload["username"] = ("backupmanager · " + source)[:80]
    for e in payload.get("embeds") or []:
        e["author"] = {"name": (source + (" · " + detail if detail else ""))[:250]}
    return payload


def notify_secrets() -> dict:
    try:
        return json.loads(NOTIFY_SECRETS.read_text())
    except (OSError, ValueError):
        return {}


def save_notify_secrets(d: dict) -> None:
    NOTIFY_SECRETS.parent.mkdir(parents=True, exist_ok=True)
    fd = os.open(NOTIFY_SECRETS, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
    with os.fdopen(fd, "w") as fh:
        json.dump(d, fh)


def send_notifications(state: dict, title: str, text: str, ok: bool = False, discord: bool = True,
                       is_success_event: bool = False, source: str = "", detail: str = "",
                       report: dict | None = None, webhook: str | None = None, color: int | None = None,
                       extras: bool = True) -> list[str]:
    """Send to every configured channel. Returns what went wrong (empty = all fine). 'source' names the part of
    backupmanager that's reporting (shown as the sender / subject prefix). report["sent"] = how many arrived.
    webhook: the Discord channel to use (None = the default one); color: the Discord colour (else red / green);
    extras=False: Discord only (a job set to send there only). A success goes to the other services only when
    'on success' is set there — to Discord it goes, as the scripts' own messages always did."""
    report = report if report is not None else {}
    report["sent"] = 0
    source = source or "backupmanager"
    detail = detail or socket.gethostname()
    tagged = f"[{source}] {title}" if source != "backupmanager" else title
    import urllib.request
    cfg, sec = notify_cfg(state), notify_secrets()
    if is_success_event and not cfg.get("on_success"):
        if webhook is None:
            return []
        extras = False   # (a job's own success message: Discord only, like its script would have sent it)
    errors = []
    hook = default_webhook(state) if webhook is None else webhook

    def post(url: str, data: bytes, headers: dict) -> None:
        req = urllib.request.Request(url, data=data, headers={"User-Agent": "backupmanager", **headers})
        urllib.request.urlopen(req, timeout=20).read()
        report["sent"] += 1

    if discord and hook and hook.startswith("https://"):
        try:
            post(hook, json.dumps(tag_payload(
                {"embeds": [{"title": title, "description": text[:3800],
                             "color": color if color is not None else (COLOR_OK if ok else 15158332)}]},
                source, detail)).encode(), {"Content-Type": "application/json"})
        except Exception as e:
            errors.append(f"Discord: {e}")
    if not extras:
        return errors
    if cfg.get("ntfy_url"):
        try:
            h = {"Title": tagged.encode("ascii", "ignore").decode().strip() or "backupmanager",
                 "Priority": "default" if ok else "high", "Tags": "white_check_mark" if ok else "warning"}
            if sec.get("ntfy_token"):
                h["Authorization"] = f"Bearer {sec['ntfy_token']}"
            post(cfg["ntfy_url"], text.encode(), h)
        except Exception as e:
            errors.append(f"ntfy: {e}")
    if cfg.get("gotify_url") and sec.get("gotify_token"):
        try:
            post(cfg["gotify_url"].rstrip("/") + "/message?token=" + sec["gotify_token"],
                 json.dumps({"title": tagged, "message": f"{source} · {detail}\n\n{text}",
                             "priority": 4 if ok else 8}).encode(),
                 {"Content-Type": "application/json"})
        except Exception as e:
            errors.append(f"Gotify: {e}")
    if cfg.get("email_to") and cfg.get("smtp_host"):
        try:
            import smtplib
            from email.message import EmailMessage
            m = EmailMessage()
            m["Subject"], m["To"] = tagged, cfg["email_to"]
            m["From"] = cfg.get("email_from") or cfg.get("smtp_user") or f"backupmanager@{socket.gethostname()}"
            m.set_content(f"From: {source} · {detail}\n\n{text}")
            port = int(cfg.get("smtp_port") or 587)
            import ssl
            tls = ssl.create_default_context()   # the server's certificate is checked (else anyone in between
            if cfg.get("smtp_verify") is False:   # (your choice, for a self-signed one: Notifications › email)
                tls.check_hostname, tls.verify_mode = False, ssl.CERT_NONE
            if cfg.get("smtp_security") == "ssl":   # could read the login)
                srv = smtplib.SMTP_SSL(cfg["smtp_host"], port, timeout=30, context=tls)
            else:
                srv = smtplib.SMTP(cfg["smtp_host"], port, timeout=30)
            try:   # (closed whatever happens: a refused login doesn't leave the connection open)
                if cfg.get("smtp_security") == "starttls":
                    srv.starttls(context=tls)
                if cfg.get("smtp_user"):
                    srv.login(cfg["smtp_user"], sec.get("smtp_pass", ""))
                srv.send_message(m)
                report["sent"] += 1
                srv.quit()
            finally:
                srv.close()
        except Exception as e:
            errors.append(f"email: {e}")
    if sec.get("webhook_url"):      # n8n, Home Assistant, Node-RED, Zapier, Make…: plain JSON
        try:
            post(sec["webhook_url"], json.dumps({
                "title": title, "text": text, "ok": ok, "status": "ok" if ok else "problem", "source": source,
                "detail": detail, "host": socket.gethostname(), "time": time.strftime("%Y-%m-%dT%H:%M:%S%z"),
                "app": "backupmanager", "version": APP_VERSION}).encode(), {"Content-Type": "application/json"})
        except Exception as e:
            errors.append(f"Webhook: {e}")
    if sec.get("apprise_urls"):
        if not shutil.which("apprise"):
            errors.append("Apprise: not installed (pip install apprise, or your package manager)")
        else:
            cf = ""
            try:
                fd, cf = tempfile.mkstemp(prefix="bm-apprise-", suffix=".txt")   # the URLs hold tokens: not on argv
                with os.fdopen(fd, "w") as fh:
                    fh.write("\n".join(u.strip() for u in sec["apprise_urls"].split() if u.strip()) + "\n")
                r = subprocess.run(["apprise", "-t", tagged, "-b", f"{source} · {detail}\n\n{text}"[:3800],
                                    "-n", "success" if ok else "failure", "--config", cf],
                                   capture_output=True, text=True, timeout=60)
                if r.returncode != 0:
                    errors.append(f"Apprise: {(r.stderr or r.stdout).strip()[-200:]}")
                else:
                    report["sent"] += 1
            except (OSError, subprocess.TimeoutExpired) as e:
                errors.append(f"Apprise: {e}")
            finally:
                if cf:
                    with contextlib.suppress(OSError):
                        os.unlink(cf)
    return errors


# --- 📈 Prometheus: a node_exporter textfile with each job's state ---
PROM_FILE = HOME / ".local" / "share" / "backupmanager" / "backupmanager.prom"


def prom_metrics(state: dict) -> str:
    def lab(**kw) -> str:
        return "{" + ",".join(f'{k}="{str(v).replace(chr(92), chr(92) * 2).replace(chr(34), chr(92) + chr(34))}"'
                              for k, v in kw.items()) + "}"
    L = ["# HELP bm_backup_last_success_timestamp_seconds When the job last finished without errors.",
         "# TYPE bm_backup_last_success_timestamp_seconds gauge",
         "# HELP bm_backup_last_run_ok 1 if the newest run succeeded, 0 if it failed, -1 if unknown.",
         "# TYPE bm_backup_last_run_ok gauge",
         "# HELP bm_backup_overdue 1 if the job hasn't succeeded within its schedule (plus slack).",
         "# TYPE bm_backup_overdue gauge",
         "# HELP bm_repository_size_bytes Size of the job's first destination, as last measured.",
         "# TYPE bm_repository_size_bytes gauge",
         "# HELP bm_destination_days_until_full Days until the destination is full at the current growth.",
         "# TYPE bm_destination_days_until_full gauge"]
    for r in backup_health(state):
        lb = lab(job=r["name"], kind=r["kind_raw"])
        if r["last_success"]:
            L.append(f"bm_backup_last_success_timestamp_seconds{lb} {int(r['last_success'])}")
        L.append(f"bm_backup_last_run_ok{lb} {1 if r['last_ok'] else 0 if r['last_ok'] is False else -1}")
        L.append(f"bm_backup_overdue{lb} {1 if r['stale'] else 0}")
        if r["size"]:
            L.append(f"bm_repository_size_bytes{lb} {int(r['size'])}")
    for f in disk_forecast(state):
        if f["days"] is not None:
            L.append(f"bm_destination_days_until_full{lab(job=f['name'], kind=f['kind'], dest=f['dest'])} "
                     f"{round(f['days'], 1)}")
    L.append(f"bm_info{lab(version=APP_VERSION, host=socket.gethostname())} 1")
    return "\n".join(L) + "\n"


def write_prom_metrics(state: dict) -> None:
    """Writes the metrics file if it's switched on (Notifications). Never raises."""
    cfg = notify_cfg(state)
    if not cfg.get("prometheus"):
        return
    try:
        p = Path(os.path.expanduser(cfg.get("prom_path") or str(PROM_FILE)))
        p.parent.mkdir(parents=True, exist_ok=True)
        tmp = p.with_name(p.name + ".tmp")
        tmp.write_text(prom_metrics(state))
        tmp.chmod(0o644)
        tmp.replace(p)
    except Exception:  # noqa: BLE001
        pass


# --- 📡 Check-ins (dead-man's switch): an outside service notices when backups — or the whole computer — go quiet ---
CHECKIN_BIN = CONFIG_DIR / "bin" / "bm-checkin.sh"
HEARTBEAT_UNIT = "backupmanager-heartbeat"


def checkin_cfg() -> dict:
    c = notify_secrets().get("checkin") or {}
    return {"kind": c.get("kind", "off"), "base": c.get("base") or "https://hc-ping.com", "key": c.get("key", ""),
            "url_ok": c.get("url_ok", ""), "url_fail": c.get("url_fail", ""),
            "heartbeat": bool(c.get("heartbeat", True)), "minutes": int(c.get("minutes") or 15)}


def checkin_slug(*parts: str) -> str:
    s = re.sub(r"[^a-z0-9]+", "-", " ".join(p for p in parts if p).lower()).strip("-")
    return s[:90] or "backupmanager"


def checkin_script(c: dict) -> str:
    q = shlex.quote
    return f"""#!/usr/bin/env bash
# bm-checkin.sh ok|fail|start SOURCE NAME — generated by backupmanager (Notifications › 📡 Check-ins).
# Tells an outside monitor that a job ran, so it can warn you when one stops running (or the computer is off).
MODE="$1"; SRC="$2"; NAME="$3"
HOST=$(hostname -s 2>/dev/null || hostname)
slug() {{ printf '%s' "$*" | tr 'A-Z' 'a-z' | sed -E 's/[^a-z0-9]+/-/g; s/^-+//; s/-+$//' | cut -c1-90; }}
KIND={q(c['kind'])}; BASE={q(c['base'].rstrip('/'))}; KEY={q(c['key'])}
URL_OK={q(c['url_ok'])}; URL_FAIL={q(c['url_fail'])}
S=$(slug "$HOST $SRC $NAME")
case "$KIND" in
  hc)  U="$BASE/$KEY/$S"; case "$MODE" in fail) U="$U/fail" ;; start) U="$U/start" ;; esac; U="$U?create=1" ;;
  url) [ "$MODE" = start ] && exit 0
       if [ "$MODE" = fail ]; then U="$URL_FAIL"; else U="$URL_OK"; fi
       U="${{U//\\{{job\\}}/$S}}" ;;
  *)   exit 0 ;;
esac
[ -n "$U" ] || exit 0
if command -v curl >/dev/null 2>&1; then curl -fsS -m 10 --retry 3 -o /dev/null -K <(printf 'url = "%s"\\n' "$U") 2>/dev/null
else printf '%s\\n' "$U" | wget -q -T 10 -O /dev/null -i - 2>/dev/null; fi
exit 0
"""


def checkin_install(c: dict) -> tuple[bool, str]:
    """Write the helper and the heartbeat timer (or remove them when check-ins are off)."""
    svc, tmr = SYSTEMD_USER_DIR / f"{HEARTBEAT_UNIT}.service", SYSTEMD_USER_DIR / f"{HEARTBEAT_UNIT}.timer"
    if c["kind"] == "off":
        CHECKIN_BIN.unlink(missing_ok=True)
        run_systemctl_user("disable", "--now", f"{HEARTBEAT_UNIT}.timer")
        svc.unlink(missing_ok=True)
        tmr.unlink(missing_ok=True)
        run_systemctl_user("daemon-reload")
        return True, "Check-ins are off."
    try:
        CHECKIN_BIN.parent.mkdir(parents=True, exist_ok=True)
        fd = os.open(CHECKIN_BIN, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o700)
        with os.fdopen(fd, "w") as fh:
            fh.write(checkin_script(c))
        os.chmod(CHECKIN_BIN, 0o700)   # (it holds the ping key; root's jobs check in through the 📮 outbox now)
    except OSError as e:
        return False, f"Couldn't write {CHECKIN_BIN}: {e.strerror or e}"
    if not c["heartbeat"]:
        run_systemctl_user("disable", "--now", f"{HEARTBEAT_UNIT}.timer")
        svc.unlink(missing_ok=True)
        tmr.unlink(missing_ok=True)
        run_systemctl_user("daemon-reload")
        return True, "Check-ins on (jobs only — no computer heartbeat)."
    try:
        SYSTEMD_USER_DIR.mkdir(parents=True, exist_ok=True)
        svc.write_text(f"[Unit]\nDescription=backupmanager: tell the monitor this computer is on\n\n"
                       f"[Service]\nType=oneshot\nExecStart=/bin/bash {CHECKIN_BIN} ok Computer alive\n")
        tmr.write_text(f"[Unit]\nDescription=backupmanager: computer heartbeat\n\n[Timer]\nOnBootSec=2min\n"
                       f"OnUnitActiveSec={max(1, c['minutes'])}min\nPersistent=true\n\n[Install]\nWantedBy=timers.target\n")
    except OSError as e:
        return False, f"Couldn't write the heartbeat timer: {e.strerror}"
    run_systemctl_user("daemon-reload")
    ok, out = run_systemctl_user("enable", "--now", f"{HEARTBEAT_UNIT}.timer")
    return ok, (f"Check-ins on: every backup reports in, and this computer sends a heartbeat every "
                f"{c['minutes']} min." if ok else out)


def checkin_send(mode: str, source: str, name: str) -> None:
    """Called for every job message (--notify): success → ok, failure → fail. Never raises."""
    if not CHECKIN_BIN.exists() or mode not in ("ok", "fail", "start"):
        return
    try:
        if CHECKIN_BIN.stat().st_mode & 0o077:   # (made before .104: readable by everyone — it holds the ping key)
            os.chmod(CHECKIN_BIN, 0o700)
    except OSError:
        pass
    try:
        subprocess.run(["bash", str(CHECKIN_BIN), mode, source or "job", name or ""], capture_output=True, timeout=45)
    except (OSError, subprocess.TimeoutExpired):
        pass


def checkin_bash(source: str, name_expr: str) -> str:  # name_expr: the job's name (quoted for bash here)
    """Bash for your scripts that report results themselves (syncs): ckin ok|fail. (Root's jobs check in through
    the 📮 outbox.)"""
    return (f'ckin() {{ [[ -x "{CHECKIN_BIN}" ]] && ( "{CHECKIN_BIN}" "$1" "{_bash_dq(source)}" '
            f'"{_bash_dq(name_expr)}" >/dev/null 2>&1 & ); return 0; }}   # bm-checkin')


def notify_hook_line(extras: bool = True, checkin: bool = True) -> str:
    """Bash line added to the scripts' notify functions: forwards each message to ntfy / Gotify / email (and does
    the check-in, metrics and unusual-backup checks). extras=False: this job doesn't send to those services."""
    py = str(VENV_PYTHON) if VENV_PYTHON.exists() else "python3"
    env = ("" if extras else "BM_EXTRAS=0 ") + ("" if checkin else "BM_CHECKIN=0 ")   # (sync jobs check in themselves)
    return (f'[[ -f "{CFGBAK_JOB_BIN}" ]] && ( {env}"{py}" "{CFGBAK_JOB_BIN}" --notify "$TITLE" "$COLOR" "$DETAIL" '
            '"${BM_SOURCE:-}" "${BM_DETAIL:-}" >/dev/null 2>&1 & )')


def add_notify_hook_to_scripts() -> int:
    """Existing user scripts: forward their messages to the extra channels too."""
    n = 0
    old = 'local TITLE="$1" COLOR="$2" DETAIL="$3"\n'
    for f in SCRIPTS_DIR.glob("*.sh"):
        try:
            t = f.read_text()
        except OSError:
            continue
        if old not in t or "--notify" in t:
            continue
        f.write_text(t.replace(old, old + "    " + notify_hook_line() + "\n"))
        gen_rehash(f, t)
        n += 1
    return n


# --- backup health ---
def _job_logs(kind: str, job: dict) -> tuple[Path, str]:
    if kind == "backrest":
        return BR_LOG_DIR, br_unit_base(job)
    if kind == "restic":
        return RESTIC_LOGS_DIR, job["name"]
    return backup_logs_dir(kind), job["name"]


def job_log_name_ok(slug: str, name: str) -> bool:
    """A log of this job — not of another job whose name starts the same ('photos' vs 'photos-cloud')."""
    return bool(re.match(rf"^{re.escape(slug)}-\d{{4}}-\d\d-\d\d", name))


def job_log_files(kind: str, job: dict, limit: int = 40) -> list[Path]:
    """The job's run logs, newest first."""
    log_dir, slug = _job_logs(kind, job)
    try:
        return sorted((p for p in Path(log_dir).glob(f"{slug}-*.log") if job_log_name_ok(slug, p.name)),
                      key=lambda p: p.stat().st_mtime, reverse=True)[:limit]
    except OSError:
        return []


def backup_log_verdict(tail: str) -> bool | None:
    """From the end of a run's log: True = it worked, False = it failed, None = can't tell (still running,
    killed, or an old log format)."""
    ok = ("Completed " in tail and " backup " in tail) or "=== done" in tail
    bad = "finished with errors" in tail or "backup failed" in tail or "!!!" in tail
    return True if ok and not bad else (False if bad else None)


def last_backup_results(kind: str, job: dict) -> dict:
    """Newest run's result and the time of the newest successful run, read from the job's logs."""
    logs = job_log_files(kind, job)
    res = {"last_time": None, "last_ok": None, "last_success": None, "needs_repair": False}
    for i, lp in enumerate(logs):
        try:
            with open(lp, "rb") as fh:
                fh.seek(max(0, lp.stat().st_size - 6000))
                tail = fh.read().decode("utf-8", "replace")
        except OSError:
            continue
        verdict = backup_log_verdict(tail)
        if i == 0:
            res["last_time"] = lp.stat().st_mtime
            res["last_ok"] = verdict
            res["needs_repair"] = kind in ("restic", "backrest") and verdict is not True and \
                bool(RESTIC_REPAIR_RE.search(tail))
        if verdict is True:
            res["last_success"] = lp.stat().st_mtime
            break
    return res


_INTERVAL_CACHE: dict[str, float | None] = {}


def expected_interval_days(schedule: str) -> float | None:
    """The longest gap between two runs of this schedule, in days (None = runs only by hand). Worked out by
    systemd itself, so every-N-days, weekday-only, twice-a-month and monthly-on-the-10th schedules are right."""
    sc = (schedule or "").strip()
    if not sc or sc.lower() == "manual":
        return None
    if sc in _INTERVAL_CACHE:
        return _INTERVAL_CACHE[sc]
    val = None
    if shutil.which("systemd-analyze"):
        rc, out = _run_quiet(["systemd-analyze", "calendar", "--iterations=12", sc], timeout=10)
        stamps = re.findall(r"(?:Next elapse|Iter(?:ation|\.) #\d+):\s+\w+ (\d{4}-\d\d-\d\d \d\d:\d\d:\d\d)", out) if rc == 0 else []
        ts = [time.mktime(time.strptime(s, "%Y-%m-%d %H:%M:%S")) for s in stamps]
        gaps = [b - a for a, b in zip(ts, ts[1:]) if b > a]
        if gaps:
            val = max(gaps) / 86400
    if val is None:
        val = _interval_guess(sc.lower())
    _INTERVAL_CACHE[sc] = val
    return val


def _interval_guess(sc: str) -> float:
    """Without systemd-analyze: a rough guess from the words."""
    if "monthly" in sc or re.search(r"\*-\*-0?1\b", sc):
        return 32
    if "weekly" in sc or re.search(r"\b(mon|tue|wed|thu|fri|sat|sun)\b", sc):
        return 8
    return 1


def backup_health(state: dict, kinds: tuple[str, ...] | None = None) -> list[dict]:
    """One row per backup job: when it last succeeded, whether that's too long ago, last check, size."""
    cfg = notify_cfg(state)
    rows = []
    jobs = [("restic", j) for j in state.get("restic_jobs", [])] + \
        [(j.get("engine", "borg"), j) for j in state.get("backup_jobs", [])] + \
        [("backrest", j) for j in state.get("backrest_jobs", [])]
    if kinds:
        jobs = [(k, j) for k, j in jobs if k in kinds]
    now = time.time()
    sizes = state.get("repo_sizes") or {}
    for kind, j in jobs:
        r = last_backup_results(kind, j)
        sched = j.get("schedule", "manual") or "manual"
        interval = expected_interval_days(sched)
        age = (now - r["last_success"]) / 86400 if r["last_success"] else None
        limit = None if interval is None else max(interval, 1) + max(0, int(cfg.get("stale_days", 2)) - 1)
        off = bool(j.get("health_off"))      # ✅ What's Checked: left out of overdue alerts and reports
        stale = not off and limit is not None and (age is None or age > limit)
        key = f"{kind}:{j['name']}"
        sz = sizes.get(key) or {}
        rows.append({"kind": "restic (Backrest)" if kind == "backrest" else kind, "kind_raw": kind,
                     "name": j.get("plan_id") or j["name"], "job": j, "schedule": sched, "age": age, "stale": stale,
                     "last_ok": r["last_ok"], "last_time": r["last_time"], "last_success": r["last_success"],
                     "needs_repair": r.get("needs_repair", False), "off": off,
                     "check": " · ".join(x for x in (last_check_result(kind, j), last_drill_result(kind, j)) if x),
                     "size": sz.get("bytes"), "growth": size_growth(sz), "key": key})
    return rows


