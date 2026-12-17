# =========================================================================================
# --- NOTIFICATIONS (Discord, ntfy, Gotify, email), BACKUP HEALTH, REPOSITORY SIZES ---
# =========================================================================================
NOTIFY_SECRETS = CONFIG_DIR / "notify-secrets.json"
NOTIFY_DEFAULTS = {"desktop": False, "ntfy_url": "", "gotify_url": "", "email_to": "", "email_from": "", "smtp_host": "",
                   "smtp_port": 587, "smtp_user": "", "smtp_security": "starttls", "on_success": False,
                   "digest": True, "digest_day": "Mon", "stale_alerts": True, "stale_days": 2,
                   "discord_levels": ["error", "warning", "success"], "anomaly_alerts": True, "anomaly_factor": 5,
                   # (the owner, 2026-12-15 — the safe choice first, the others behind ⚙️ Advanced…)
                   "warn_repeat": "daily", "off_overdue": True, "space_repeat": "worse"}
WARN_REPEATS = [("Once a day while it lasts (recommended)", "daily"), ("At every run", "always"),
                ("Once, until it's gone and comes back", "once")]
SPACE_REPEATS = [("When it gets worse, and once a week (recommended)", "worse"), ("Every day", "daily")]
WARN_REPEAT_FILE = CONFIG_DIR / "warn-repeat"     # read by the scripts at run time; absent = once a day
COLOR_OK = 3066993
DISCORD_LEVELS_FILE = CONFIG_DIR / "discord-levels"   # read by the backup scripts at run time; absent = send all
DISCORD_LEVELS = ("error", "warning", "success")


def discord_levels_bash(color_var: str) -> str:
    """Bash for a notify function: return early when this kind of message is switched off for Discord."""
    f = shlex.quote(str(DISCORD_LEVELS_FILE))
    return (f'case "{color_var}" in 3066993) _LVL=success ;; 15105570|16753920|16776960) _LVL=warning ;; '
            f'*) _LVL=error ;; esac\n'
            f'    if [ -f {f} ] && [ "${{BM_FORCE:-}}" != 1 ] && ! grep -qw "$_LVL" {f}; then return 0; fi   # discord-levels')


def write_warn_repeat(how: str) -> None:
    WARN_REPEAT_FILE.parent.mkdir(parents=True, exist_ok=True)
    put_file(WARN_REPEAT_FILE, (how if how in ("daily", "always", "once") else "daily") + "\n", 0o644)


def write_discord_levels(levels: list[str]) -> None:
    DISCORD_LEVELS_FILE.parent.mkdir(parents=True, exist_ok=True)
    put_file(DISCORD_LEVELS_FILE, " ".join(levels) + "\n", 0o644)     # (empty would mean: none sent)


BM_TAG_FN = r"""bm_tag() {   # adds which system sent the alert (Discord sender name + header line)
    command -v python3 >/dev/null 2>&1 || { printf '%s' "$1"; return; }
    python3 -I -c 'import json,sys
try:
    p = json.loads(sys.argv[1])
except Exception:
    print(sys.argv[1]); sys.exit()
src, det = sys.argv[2], sys.argv[3]
p["username"] = ("backupmanager · " + src)[:80]
# (Discord refuses a whole message over its limits — a long log tail must not lose the alert)
def _fit(e):
    e["title"] = str(e.get("title") or "")[:256]
    if "description" in e:
        e["description"] = str(e["description"])[:4000]
    e["fields"] = [dict(f, name=str(f.get("name") or "-")[:256], value=str(f.get("value") or "-")[:1000])
                   for f in (e.get("fields") or [])[:25]]
    over = len(json.dumps(e, ensure_ascii=False)) - 5800
    if over > 0 and e.get("description"):
        e["description"] = e["description"][:max(200, len(e["description"]) - over)]
    for f in e["fields"][::-1]:
        if len(json.dumps(e, ensure_ascii=False)) <= 5800:
            break
        f["value"] = f["value"][:200]
    return e
for e in p.get("embeds") or []:
    e["author"] = {"name": (src + (" · " + det if det else ""))[:250]}
    _fit(e)
print(json.dumps(p))' "$1" "${BM_SOURCE:-backupmanager}" "${BM_DETAIL:-}" 2>/dev/null || printf '%s' "$1"
}
# (waking from sleep, the first alert goes out before the network is back: tried for about two minutes)
bm_discord_post() {   # bm_discord_post PAYLOAD — to $DISCORD_WEBHOOK; with BM_ATTACH set (a report): the file attached
    local P A T="" N CODE=""
    P=$(bm_tag "$1")
    A="${BM_ATTACH:-}"
    if [[ -n "$A" && -f "$A" && ! -L "$A" ]]; then
        N=$(basename -- "$A"); N=$(printf '%s' "$N" | tr -c 'A-Za-z0-9._-' '_')   # (no newline turned into _)
        if (( $(stat -c %s -- "$A" 2>/dev/null || echo 0) > 7000000 )); then   # (Discord's limit: ~8 MB a file)
            T=$(mktemp) || T=""
            [[ -n "$T" ]] && { head -c 7000000 -- "$A"; printf '\n\n... cut here: too big for the alert. The whole list is on %s in %s\n' "$(uname -n)" "$A"; } > "$T" && A="$T"
        fi
        CODE=$(curl -s -o /dev/null -w '%{http_code}' --retry 7 --retry-max-time 240 --retry-all-errors --proto =https --proto-redir =https -m 60 -X POST -F "payload_json=<-" \
            -F "files[0]=@$A;type=text/plain;filename=$N" -K <(printf 'url = "%s"\n' "$DISCORD_WEBHOOK") <<<"$P" 2>/dev/null)
        [[ -n "$T" ]] && rm -f -- "$T"
        bm_discord_took "$CODE"
        return
    fi
    CODE=$(curl -s -o /dev/null -w '%{http_code}' --retry 7 --retry-max-time 240 --retry-all-errors --proto =https --proto-redir =https -m 30 -H "Content-Type: application/json" -X POST -d "$P" -K <(printf 'url = "%s"\n' "$DISCORD_WEBHOOK") 2>/dev/null)   # (the address: not on curl's command line)
    bm_discord_took "$CODE"
}
bm_discord_took() {   # bm_discord_took HTTP-CODE → 0 when Discord took it. A deleted webhook answers too: that counted as delivered
    [[ "$1" == 2* ]] && return 0
    local F="${XDG_CONFIG_HOME:-$HOME/.config}/backupmanager/alert-errors.log"
    [[ -d "${F%/*}" ]] && printf '%s\t%s: discord: %s\n' "$(date +%s)" "${BM_SOURCE:-alert}" \
        "$([[ "$1" == 000 || -z "$1" ]] && echo "can't reach Discord" || echo "Discord answered HTTP $1$([[ "$1" == 404 || "$1" == 401 ]] && echo " (the webhook was deleted?)")")" >> "$F" 2>/dev/null
    return 1
}"""


def bm_tag_bash(source: str, detail: str) -> str:
    """The lines a generated script needs so its alerts carry their source."""
    return (f'BM_SOURCE="{_bash_dq(source)}"\nBM_DETAIL="{_bash_dq(detail)} on $(uname -n)"\n' + BM_TAG_FN + "\n")


def save_notify_secrets(d: dict) -> None:
    put_file(NOTIFY_SECRETS, json.dumps(d))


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
        debug_swallowed("write_prom_metrics")


# --- 📡 Check-ins (dead-man's switch): an outside service notices when backups — or the whole computer — go quiet ---
CHECKIN_BIN = CONFIG_DIR / "bin" / "bm-checkin.sh"
HEARTBEAT_UNIT = "backupmanager-heartbeat"


def checkin_cfg() -> dict:
    c = notify_secrets().get("checkin") or {}
    return {"kind": c.get("kind", "off"), "base": c.get("base") or "https://hc-ping.com", "key": c.get("key", ""),
            "url_ok": c.get("url_ok", ""), "url_fail": c.get("url_fail", ""),
            "heartbeat": bool(c.get("heartbeat", True)), "minutes": int(c.get("minutes") or 15)}


def checkin_slug(*parts: str) -> str:
    text = " ".join(p for p in parts if p)
    s = re.sub(r"[^a-z0-9]+", "-", text.lower()).strip("-")[:90]
    # (letters that don't fit in an address — "Фото", "Музыка" — all came out the same: one's success hid the other's
    # failure. Only such names get a mark of their own: every other address stays as it is)
    if re.search(r"[^\x00-\x7f]", text):
        s = (s[:80] + "-" + hashlib.md5(text.encode("utf-8", "replace")).hexdigest()[:6]).strip("-")
    return s or "backupmanager"


def checkin_script(c: dict) -> str:
    q = shlex.quote
    return f"""#!/usr/bin/env bash
# bm-checkin.sh ok|fail|start SOURCE NAME — generated by backupmanager (Notifications › 📡 Check-ins).
# Tells an outside monitor that a job ran, so it can warn you when one stops running (or the computer is off).
MODE="$1"; SRC="$2"; NAME="$3"
HOST=$(uname -n); HOST=${{HOST%%.*}}      # (not every computer has the hostname program: its name was missing)
slug() {{ printf '%s' "$*" | tr 'A-Z' 'a-z' | sed -E 's/[^a-z0-9]+/-/g; s/^-+//; s/-+$//' | cut -c1-90; }}
mark() {{ LC_ALL=C grep -q '[^ -~]' <<< "$1" || {{ slug "$1"; return; }}      # (letters an address can't hold: a mark of its own)
    local s; s="$(slug "$1" | cut -c1-80)-$(printf '%s' "$1" | md5sum | cut -c1-6)"; printf '%s' "${{s#-}}"; }}
KIND={q(c['kind'])}; BASE={q(c['base'].rstrip('/'))}; KEY={q(c['key'])}
URL_OK={q(c['url_ok'])}; URL_FAIL={q(c['url_fail'])}
S=$(mark "$HOST $SRC${{NAME:+ $NAME}}")
case "$KIND" in
  hc)  U="$BASE/$KEY/$S"; case "$MODE" in fail) U="$U/fail" ;; start) U="$U/start" ;; esac; U="$U?create=1" ;;
  url) [ "$MODE" = start ] && exit 0
       if [ "$MODE" = fail ]; then U="$URL_FAIL"; else U="$URL_OK"; fi
       U="${{U//\\{{job\\}}/$S}}" ;;
  *)   exit 0 ;;
esac
[ -n "$U" ] || exit 0
RC=0
if command -v curl >/dev/null 2>&1; then curl -fsS -m 10 --retry 3 -o /dev/null -K <(printf 'url = "%s"\\n' "$U") 2>/dev/null || RC=$?
else printf '%s\\n' "$U" | wget -q -T 10 -O /dev/null -i - 2>/dev/null || RC=$?; fi
[ -n "${{BM_CHECKIN_TEST:-}}" ] && exit "$RC"     # (the test button wants to know; a job never fails because of a check-in)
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
        # (it holds the ping key; root's jobs check in through the 📮 outbox now)
        put_file(CHECKIN_BIN, checkin_script(c), 0o700)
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
        put_file(svc, f"[Unit]\nDescription=backupmanager: tell the monitor this computer is on\n\n"
                      f"[Service]\nType=oneshot\nExecStart=/bin/bash {CHECKIN_BIN} ok Computer alive\n", None)
        put_file(tmr, f"[Unit]\nDescription=backupmanager: computer heartbeat\n\n[Timer]\nOnBootSec=2min\n"
                      f"OnUnitActiveSec={max(1, c['minutes'])}min\nPersistent=true\n\n[Install]\nWantedBy=timers.target\n", None)
    except OSError as e:
        return False, f"Couldn't write the heartbeat timer: {e.strerror}"
    run_systemctl_user("daemon-reload")
    ok, out = run_systemctl_user("enable", "--now", f"{HEARTBEAT_UNIT}.timer")
    return ok, (f"Check-ins on: every backup reports in, and this computer sends a heartbeat every "
                f"{c['minutes']} min." if ok else out)


def checkin_bash(source: str, name_expr: str) -> str:  # name_expr: the job's name (quoted for bash here)
    """Bash for your scripts that report results themselves (syncs): ckin ok|fail. (Root's jobs check in through
    the 📮 outbox.)"""
    return (f'ckin() {{ [[ -x "{CHECKIN_BIN}" ]] && ( "{CHECKIN_BIN}" "$1" "{_bash_dq(source)}" '
            f'"{_bash_dq(name_expr)}" >/dev/null 2>&1 200>&- ); return 0; }}   # bm-checkin (waited for: systemd ends what a timer leaves running)')


ALERT_REPEATS = [("Once, then \"still failing\" every hour (recommended)", "hourly"),     # (label, value)
                 ("Once — then quiet until it works again", "once"), ("Every time it fails", "always")]


def alert_gate_bash(key: str, policy: str = "hourly", root: bool = False) -> str:
    """Bash: bm_gate TITLE COLOR → 0 = send it (BM_GATE_TITLE set), 1 = not this time. The same failure alerts
    once, then (hourly) "still failing ×N" once an hour or (once) not again — and when it works again, one
    "✅ Recovered" (sent even where success messages are off: BM_FORCE). A sync to an offline NAS used to alert
    every few minutes — and Discord then blocks the channel, so other jobs' alerts were lost too."""
    pol = policy if policy in ("hourly", "once", "always") else "hourly"
    # (root: nothing in your home folder is read or run. It passes every warning on; the 📮 outbox's delivery, which runs as you,
    # applies your "once a day" and does the check-in)
    how = "HOW=always" if root else f'HOW=$(cat -- "{_bash_dq(str(WARN_REPEAT_FILE))}" 2>/dev/null)'
    ck = _bash_dq(str(CHECKIN_BIN))
    ckin = ":" if root else (f'[[ -x "{ck}" ]] && "{ck}" ok "${{BM_SOURCE:-}}" "${{BM_DETAIL% on *}}" >/dev/null 2>&1 200>&-')
    return f"""BM_GATE_KEY={shlex.quote(re.sub(r"[^A-Za-z0-9_.-]", "_", key))}
BM_GATE_POLICY={pol}
bm_gate() {{   # bm_gate TITLE COLOR
    local D="${{XDG_CACHE_HOME:-$HOME/.cache}}/backupmanager/alert-gate" S L N NOW
    local F="$D/$BM_GATE_KEY"
    NOW=$(date +%s)
    [[ -f "$F" ]] && read -r S L N < "$F"
    S=${{S:-ok}}; [[ "$L" =~ ^[0-9]+$ ]] || L=0; [[ "$N" =~ ^[0-9]+$ ]] || N=0
    (( L > $(date +%s) )) && L=0   # (written while the clock was ahead: never "too soon" for hours)
    mkdir -p "$D" 2>/dev/null
    BM_GATE_TITLE="$1"; BM_FORCE=""; export BM_FORCE
    BM_GATE_FILE="$F"; BM_GATE_PREV="$S $L $N"; BM_GATE_WARN=""
    # (a warning that keeps coming back — old snapshots that can't go, a file nobody may read: once a day, or as you set it
    # under Notifications › Advanced. Each kind on its own; gone with the next run that has none)
    if [[ "$2" == 3066993 ]]; then rm -f -- "$D/warn-$BM_GATE_KEY-"* 2>/dev/null
    elif [[ "$2" != 15158332 && "$1" != "✅"* ]] && [[ "$S" != fail || -z "${{BM_GATE_DONE:-}}" ]]; then
        local W WL=0 HOW
        # (what it's about counts too, not only its title: every warning of a run has the same one, and one unreadable file hid
        # "the folders are EMPTY". Many files gone is never held back)
        W="$D/warn-$BM_GATE_KEY-$(printf '%s %s' "$(printf '%s' "$1" | sed 's/[0-9][0-9]*/N/g')" "$(printf '%s' "${{DETAIL:-}}" | grep -oiE '{WARN_KINDS}' | tr '[:upper:]' '[:lower:]' | sort -u | tr '\n' ' ')$(printf '%s' "${{DETAIL:-}}" | grep -v '📄' | {{ if grep -qiE '{WARN_PLACES}' <<<"$1"; then cat; else grep -iE '{WARN_PLACES}'; fi; }} | grep -oE '(/|[A-Za-z0-9_.-]+:)[^ ,;)]+' | sed 's/[0-9][0-9]*/N/g; s/[:.]*$//' | sort -u | tr '\n' ' ')" | md5sum | cut -c1-12)"
        {how}
        [[ -f "$W" ]] && read -r WL < "$W"; [[ "$WL" =~ ^[0-9]+$ ]] && (( WL <= NOW )) || WL=0
        if (( WL > 0 )) && [[ "$HOW" != always && "$1" != *gone* && "$1" != *EMPTY* ]] && {{ [[ "$HOW" == once ]] || (( NOW - WL < 82800 )); }}; then
            # (not said again — but an outside monitor still hears that the run worked)
            if [[ -n "${{BM_GATE_DONE:-}}" ]]; then
                echo "ok $NOW 0" > "$F" 2>/dev/null
                {ckin}
            fi
            return 1
        fi
        echo "$NOW" > "$W" 2>/dev/null; BM_GATE_WARN="$W"
    elif [[ "$1" == "✅"* ]]; then BM_FORCE=1
    fi
    # (only a real failure (red) counts: a warning is sent as it is and leaves the rule alone — it mustn't hide the
    # next failure, or turn the next success into "Recovered")
    if [[ -n "${{BM_GATE_DONE:-}}" ]]; then   # (a run that completed — with warnings: it worked, for this rule)
        if [[ "$S" == fail ]]; then BM_GATE_TITLE="✅ Recovered: $1"; BM_FORCE=1; fi
        echo "ok $NOW 0" > "$F" 2>/dev/null; return 0
    fi
    [[ "$2" == 3066993 || "$2" == 15158332 ]] || return 0
    if [[ "$2" == 3066993 ]]; then
        if [[ "$S" == fail ]]; then BM_GATE_TITLE="✅ Recovered: $1"; BM_FORCE=1; fi
        echo "ok $NOW 0" > "$F" 2>/dev/null; return 0
    fi
    if [[ "$S" == fail ]]; then
        N=$((N + 1))
        case "$BM_GATE_POLICY" in
            always) ;;
            once) echo "fail $L $N" > "$F" 2>/dev/null; return 1 ;;
            *) if (( NOW - L < 3600 )); then echo "fail $L $N" > "$F" 2>/dev/null; return 1; fi ;;
        esac
        BM_GATE_TITLE="$1 (still failing: $N times since the first alert)"
        echo "fail $NOW $N" > "$F" 2>/dev/null; return 0
    fi
    echo "fail $NOW 1" > "$F" 2>/dev/null; return 0
}}
bm_gate_sent() {{   # bm_gate_sent DISCORD — 0: Discord got it · 1: it didn't · none: no webhook. An alert that reached NOBODY
    # isn't counted: the next failure alerts as the first one, and "Recovered" is still said when it works again
    BM_GOT=1
    [[ "${{BM_AR:-}}" == 0 || "$1" == 0 || -z "${{BM_GATE_PREV:-}}" ]] && return 0
    [[ "$1" == none && "${{BM_AR:-}}" != 4 ]] && return 0     # (nothing set up to send to)
    BM_GOT=0
    [[ -n "${{BM_GATE_WARN:-}}" ]] && {{ rm -f -- "$BM_GATE_WARN"; return 0; }}      # (a warning nobody got: said at the next run)
    echo "$BM_GATE_PREV" > "$BM_GATE_FILE" 2>/dev/null
    return 0
}}"""


def size_band_bash(hist: str, band: int, what: str) -> str:
    """Bash: after a backup made it, NF = the number of files it read (set by the caller). Compared with the job's
    last runs: none at all, or far fewer than usual (an emptied or unmounted source, a folder that became a link),
    or far more (something big added) → SIZE_WARN. The last 5 counts are kept in HIST."""
    return f"""if [[ "${{NF:-}}" =~ ^[0-9]+$ && -z "${{SIZE_SEEN:-}}" ]]; then
    SIZE_SEEN=1
    HIST="{hist}"
    MED=$(sort -n "$HIST" 2>/dev/null | awk '{{a[NR]=$1}} END {{if (NR) print a[int((NR + 1) / 2)]}}')
    if (( NF == 0 )); then
        SIZE_WARN="⚠️ The backup read NO files - is the source folder empty, or a drive not mounted?"
    elif [[ "$MED" =~ ^[0-9]+$ ]] && (( MED >= 20 && NF * 100 < MED * {int(band)} )); then
        SIZE_WARN="⚠️ Only $NF files this time - usually about $MED (less than {int(band)}%). Did files vanish from {what}, or a drive not mount?"
    elif [[ "$MED" =~ ^[0-9]+$ ]] && (( MED >= 100 && NF > MED * 3 )); then
        SIZE_WARN="⚠️ $NF files this time - usually about $MED: something big was added (a download folder, a VM image)?"
    fi
    {{ tail -n 4 "$HIST" 2>/dev/null; echo "$NF"; }} > "$HIST.new" 2>/dev/null && mv -f "$HIST.new" "$HIST"
fi"""


def notify_hook_line(extras: bool = True, checkin: bool = True) -> str:
    """Bash line added to the scripts' notify functions: forwards each message to ntfy / Gotify / email (and does
    the check-in, metrics and unusual-backup checks). extras=False: this job doesn't send to those services."""
    env = ("" if extras else "BM_EXTRAS=0 ") + ("" if checkin else "BM_CHECKIN=0 ")   # (sync jobs check in themselves)
    return alert_send_bash(env)   # (bm-alert.py: works without backupmanager)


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
        # (one dated in the future — the clock was ahead — was "the newest run" until that day, and hid every failure since)
        late = time.time() + 86400
        return sorted((p for p in Path(log_dir).glob(f"{slug}-*.log") if job_log_name_ok(slug, p.name)),
                      key=lambda p: (p.stat().st_mtime <= late, p.stat().st_mtime), reverse=True)[:limit]
    except OSError:
        return []


def backup_log_verdict(tail: str) -> bool | None:
    """From the end of a run's log: True = it worked, False = it failed, None = can't tell (still running,
    killed, or an old log format)."""
    # (by the script's own lines — never a file name a tool mentions: "holiday!!!.jpg", unreadable, made a good run a failure)
    mine = [ln for ln in tail.splitlines() if ln and not re.match(r"\s|/|error: |tar: |rsync: |E |\"", ln)]
    ok = any(("Completed " in ln and " backup " in ln) or "=== done" in ln for ln in mine)
    bad = any("finished with errors" in ln or "backup failed" in ln or ln.startswith("!!!") for ln in mine)
    return True if ok and not bad else (False if bad else None)


def backup_log_warned(tail: str) -> bool:
    """A run that worked but didn't back up everything (files it couldn't read, a retention that failed…): its log
    says "… with warnings" (restic / Borg / Kopia / tar jobs, from 2026.12.10.234) or the plan's skipped-files line."""
    done = [ln for ln in tail.splitlines() if re.search(r"Completed .* backup ", ln)]
    if done:   # (the last run's own line: two runs in one second share a log)
        return " with warnings" in done[-1]
    return bool(re.search(r"finished with warnings|Some files couldn't be read|item\(s\) were not backed up", tail))


_SKIP_NAME_RE = re.compile(r"^(?P<key>[A-Za-z0-9_.@-]+?)--(?P<when>20\d\d-\d\d-\d\d_\d\d-\d\d-\d\d)\.txt$")


def skipped_key(kind: str, job: dict) -> str:
    """The name a job's skipped-files reports start with (what its script calls them)."""
    return f"restic-{job['name']}" if kind == "restic" else backup_unit_base(kind, job["name"])


def skipped_reports(key: str | None = None) -> list[Path]:
    """The 📄 skipped-files reports (newest first) — all of them, or one job's."""
    out: list[Path] = []
    for d in (SKIPPED_DIR, outbox_dir()):   # (yours; and root jobs' — imported Backrest plans — from the 📮 outbox)
        try:
            out += [f for f in d.iterdir() if f.is_file() and not f.is_symlink() and
                    (m := _SKIP_NAME_RE.match(f.name)) and (key is None or m["key"] == key)]
        except OSError:
            continue
    try:
        return sorted(out, key=lambda f: f.stat().st_mtime, reverse=True)
    except OSError:
        return out


def skipped_report_info(f: Path) -> tuple[str, int]:
    """(the job it's about, how many items) from a report's first lines."""
    job, n = f.name, 0
    try:
        with open(f, encoding="utf-8", errors="replace") as fh:
            for line in [next(fh, "") for _ in range(5)]:
                if line.startswith("Job:"):
                    job = line[4:].strip()
                m = re.search(r"(\d+) item\(s\) are not", line)
                if m:
                    n = int(m.group(1))
    except OSError:
        pass
    return job, n


def skipped_reports_remove(key: str) -> None:
    """A removed job's reports go with it."""
    for f in skipped_reports(key):
        with contextlib.suppress(OSError):
            f.unlink()


def _skipped_file(kind: str, job: dict) -> Path:
    return (RESTIC_LOGS_DIR if kind == "restic" else backup_logs_dir(kind)) / f".{job['name']}.skipped-folders"


def skipped_folders(kind: str, job: dict) -> list[str]:
    """The job's folders its last run skipped (written by its script: see SOURCES_BASH)."""
    try:
        return [x for x in _skipped_file(kind, job).read_text(errors="surrogateescape").splitlines() if x]
    except OSError:
        return []


def emptied_folders(kind: str, job: dict) -> list[str]:
    """The job's folders that all held no files at its last run: old backups aren't thinned then (see SOURCES_BASH)."""
    try:
        f = _skipped_file(kind, job).with_name(f".{job['name']}.emptied")
        return [x for x in f.read_text(errors="surrogateescape").splitlines() if x]
    except OSError:
        return []


def skipped_folder_done(kind: str, job: dict, path: str, meant_empty: bool = False) -> None:
    """You decided about a skipped or emptied folder: it's no longer "had files at an earlier run", nor on a list, and nothing
    is compared with the backup from before."""
    f = _skipped_file(kind, job)
    for p in {path, path.rstrip("/"), path.rstrip("/") + "/"}:
        h = hashlib.md5(p.encode("utf-8", "surrogateescape")).hexdigest()[:12]
        with contextlib.suppress(OSError):
            f.with_name(f".{job['name']}.had-files.{h}").unlink(missing_ok=True)
        with contextlib.suppress(OSError):
            if meant_empty:      # (until it has files again: an empty folder alone no longer stops the cleaning up)
                f.with_name(f".{job['name']}.meant-empty.{h}").touch()
    lists = [(f, lambda x: x), (f.with_name(f".{job['name']}.emptied"), lambda x: x)]
    lists += [(g, lambda x: x.split("\t", 2)[-1]) for g in f.parent.glob(f".{glob_escape(job['name'])}.hold-since.*")]
    for g, name in lists:
        with contextlib.suppress(OSError):
            was = [x for x in g.read_text(errors="surrogateescape").splitlines() if x]
            left = [x for x in was if name(x) != path]
            if left and left != was:
                put_file(g, "\n".join(left) + "\n", None)      # (empty after a power cut, the old backups of the others were thinned)
            elif not left:
                g.unlink(missing_ok=True)


def last_backup_results(kind: str, job: dict) -> dict:
    """Newest run's result and the time of the newest successful run, read from the job's logs."""
    logs = job_log_files(kind, job, limit=2000)      # (it stops at the newest good one; 40 failures in a row read as "never worked")
    res = {"last_time": None, "last_ok": None, "last_success": None, "needs_repair": False, "warned": False}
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
            res["warned"] = verdict is True and backup_log_warned(tail)   # (made, but not everything: ⚠️)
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


def process_started(proc: Path) -> float:
    """When this process (/proc/PID) began: counted by the kernel since the computer started, so no clock jump moves it.
    (Its folder's own time is when somebody first looked at it: a run that hung for weeks could look new.)"""
    try:
        ticks = int((proc / "stat").read_bytes().rpartition(b")")[2].split()[19])
        age = time.clock_gettime(time.CLOCK_BOOTTIME) - ticks / os.sysconf("SC_CLK_TCK")
        return time.time() - max(0.0, age)
    except (ValueError, IndexError):
        return proc.stat().st_mtime


def script_running_since(path: str) -> float | None:
    """When the running job script at this path started (by its timer, by hand, as root), or None when it isn't.
    The oldest one: a part of it that began later has the same command line."""
    want = path.encode()
    began = []
    for d in Path("/proc").iterdir():
        if d.name.isdecimal():
            with contextlib.suppress(OSError):
                if want in (d / "cmdline").read_bytes().split(b"\0")[:4]:
                    began.append(process_started(d))
    return min(began, default=None)


def sync_overdue(state: dict) -> list[str]:
    """Syncs that should have run and didn't succeed in time — one line each. Scheduled ones by their schedule, real-time
    ones by whether they're running at all. (Only backups had this: a sync whose timer or script was gone stopped
    without anyone being told.) Paused and manual ones never."""
    out, now = [], time.time()
    slack = max(0, int(notify_cfg(state).get("stale_days", 2)) - 1)
    mute = not notify_cfg(state).get("off_overdue", True)     # ("Off" means nothing at all, if you chose that)
    for j in state.get("syncs", []):
        waits = ""
        if mute and j.get("alert") == "off":
            continue
        trig, name = j.get("trigger"), j.get("label") or j.get("id")
        if j.get("paused") or trig not in ("cron-user", "cron-root", "realtime"):
            continue
        script = sync_run_script(state, j)
        runs = script_running_since(str(script))
        if runs is not None and now - runs < 7 * 86400 and trig != "realtime":    # (a week: past that it may hang)
            continue
        try:
            ts, st, _n, why = ((sync_run_dirs(j)["status"] / f"{j['id']}.last").read_text().strip().split("|", 3) + ["", "", ""])[:4]
            last, word = float(ts), st
        except (OSError, ValueError, KeyError):
            last, word, why = None, "", ""
        if trig == "realtime":
            if not _sync_watcher_active(j):
                out.append(f"{name} (real-time sync): not running — changes aren't copied")
            continue
        gap = cron_max_gap_days(j.get("schedule") or "")
        if gap is None:
            continue
        if syncs_waiting({"syncs": [j]}):
            # (it runs, and waits for your answer: that has its own reminder, as often as you chose. Only while its last run really
            # ended that way and isn't old — exit code 7 — or a dead timer or another failure behind the question went unsaid)
            if word == "error" and why == "exit code 7" and last and -86400 < now - last <= (max(gap, 1) + slack) * 86400:
                continue
            waits = " — it also waits for your answer"
        if word != "ok":      # (it ran, but did it sync? Its last good run counts — none known: since its script was written)
            last = None
            with contextlib.suppress(OSError, ValueError, KeyError):
                last = float((sync_run_dirs(j)["status"] / f"{j['id']}.ok").read_text())
        if last and last > now + 86400:      # (the clock was ahead)
            last = None
        try:    # (never ran: counted from when its script was written)
            since = last if last else script.stat().st_mtime
        except OSError:
            since = 0
        if now - since > (max(gap, 1) + slack) * 86400:
            out.append(f"{name} (sync): " + (f"last {'good ' if word != 'ok' else ''}run {fmt_age((now - last) / 86400)}" + (
                f", it ended with '{word}'" if word and word != "ok" else "") if last else f"no good run known, the last one ended with '{word}'" if word else "hasn't run yet")
                + (f" — one is still going, since {fmt_age((now - runs) / 86400)}" if runs is not None else "") + waits)
    # config backups: the one thing a rebuild needs, and nothing looked whether it still ran
    for j in state.get("cfgbak_jobs", []):
        days = expected_interval_days(j.get("schedule") or "manual") if j.get("name") else None
        if days is None or j.get("timer_enabled") is False:
            continue
        try:
            last = float(read_cfgbak_status(j).get("last_ok") or 0)
        except (TypeError, ValueError):
            last = 0.0
        last = last if last < now + 86400 else 0.0
        try:    # (no good run known: counted from when its timer was written)
            since = max(last, (SYSTEMD_USER_DIR / f"{cfgbak_unit_base(j)}.service").stat().st_mtime)
        except OSError:
            since = last
        if now - since > (max(days, 1) + slack) * 86400:
            out.append(f"{j['name']} (config backup): " + (f"last good run {fmt_age((now - last) / 86400)}" if last else
                                                           "no good run known"))
    for j in state.get("pbs_jobs", []):
        days = expected_interval_days(j.get("schedule") or "manual") if j.get("name") else None
        if days is None:
            continue
        try:
            last = float(pbs_ok_file(j).read_text())
        except (OSError, ValueError):
            last = 0.0
        last = last if last < now + 86400 else 0.0
        try:
            since = max(last, (SCRIPTS_DIR / f"{pbs_unit_base(j)}.sh").stat().st_mtime)
        except OSError:
            since = last
        if now - since > (max(days, 1) + slack) * 86400:
            out.append(f"{j['name']} (Proxmox backup): " + (f"last good run {fmt_age((now - last) / 86400)}" if last else
                                                            "no good run known"))
    # checks and drills: what proves that a backup can be read. One that ended "in use, not checked" every time counts as not run
    for kind, j in all_jobs(state):
        for what, unit, word in (("check", check_unit_base, r"RESULT: (all repositories OK|problems)"),
                                 ("drill", drill_unit_base, r"RESULT: \d+ identical")):
            c = j.get(what) if kind in ("restic", "borg", "kopia", "tar", "backrest") else None
            if not isinstance(c, dict) or not c.get("enabled") or (mute and j.get("alert") == "off"):
                continue
            days = expected_interval_days(c.get("schedule") or CHECK_DEFAULT_SCHEDULE)
            base = unit(kind, j)
            stem = f"{what}-{job_stem(kind, j)}"
            folder = BR_LOG_DIR if kind == "backrest" else RESTIC_LOGS_DIR if kind == "restic" else backup_logs_dir(kind)
            last = 0.0
            try:
                for p in Path(folder).glob(f"{stem}-*.log"):
                    m = p.stat().st_mtime
                    if job_log_name_ok(stem, p.name) and last < m < now + 86400 and re.search(word, p.read_text(errors="replace")[-4000:]):
                        last = m
                since = max(last, ((Path("/etc/systemd/system") if kind == "backrest" else SYSTEMD_USER_DIR) / f"{base}.timer").stat().st_mtime)
            except OSError:
                since = last
            if days and now - since > (days + 3 + slack) * 86400:
                out.append(f"{j.get('plan_id') or j['name']} (its {'repository check' if what == 'check' else 'restore drill'}): " +
                           (f"last finished {fmt_age((now - last) / 86400)}" if last else "never finished"))
    # replications and snapshot schedules: root leaves a note after each good run; kept when it's delivered
    for kind, j, base in [("replication", j, rep_unit_base(j)) for j in state.get("replications", []) if j.get("name")] + \
            [("snapshot", j, snapshot_unit_base(j)) for j in state.get("snapshot_jobs", []) if j.get("name")]:
        days = expected_interval_days(j.get("schedule") or "manual")
        if days is None:
            continue
        try:
            last = float(root_ok_file(kind, j["name"]).read_text())
        except (OSError, ValueError):
            last = None
        if last and last > now + 86400:
            last = None
        script = (ROOT_LIB_DIR if kind == "replication" else _snapshot_lib_dir(base)) / f"{base}.sh"
        try:    # (no good run known: counted from when its script was written)
            since = max(last or 0, script.stat().st_mtime)
        except OSError:
            since = last or 0
        if now - since > (max(days, 1) + slack) * 86400 and now - (script_running_since(str(script)) or 0) > 7 * 86400:
            what = "replication" if kind == "replication" else "snapshot schedule"
            out.append(f"{j['name']} ({what}): " + (f"last good run {fmt_age((now - last) / 86400)}" if last else
                                                    "no good run known"))
    # files a power cut left empty: that job doesn't run, however short ago its last run was (root's were never heard of again)
    for r in emptied_files(state):
        if r["secret"] or (r["main"] and r["kind"] in ("restic", "borg", "kopia", "tar", "backrest")) or (mute and r["job"].get("alert") == "off") or \
                r["job"].get("paused"):      # (a backup's own: backup_health says it; one without its password fails, and says so)
            continue
        line = f"{r['title']}: {emptied_text(r)} — 🩺 Setup Doctor writes it again"
        if not any(x.startswith(f"{r['title']}: ") for x in out):
            out.append(line)
    return out


def needs_a_look(state: dict) -> list[str]:
    """What the reports say beside the backups' own rows, one line each: every sync that waits for your answer, is late, or whose
    last run failed or was skipped (each once), then what else is late (config backups, checks, replication…). Used by every report:
    one that only counts the syncs can't call them healthy."""
    out, mute = [], not notify_cfg(state).get("off_overdue", True)
    for j in state.get("syncs") or []:
        if not isinstance(j, dict) or j.get("paused") or (mute and j.get("alert") == "off"):
            continue
        one = {**state, "syncs": [j], "cfgbak_jobs": [], "pbs_jobs": [], "restic_jobs": [], "backup_jobs": [], "backrest_jobs": [],
               "replications": [], "snapshot_jobs": []}
        try:
            late, wait, last = sync_overdue(one), syncs_waiting(one), sync_last_run(j)
        except Exception as e:  # noqa: BLE001
            out.append(f"{sync_name(j)} (sync): couldn't be looked at ({e})")
            continue
        if late:
            out += late
        elif wait:
            out += [f"{w} — nothing is copied until you decide" for w in wait]
        elif last.startswith(("❌", "🛑", "⏹")):
            out.append(f"{sync_name(j)} (sync): last run {last}")
    try:
        out += sync_overdue({**state, "syncs": []})
    except Exception as e:  # noqa: BLE001
        out.append(f"whether the other jobs ran in time couldn't be looked at ({e})")
    return out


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
    emptied = emptied_files(state)
    for kind, j in jobs:
        r = last_backup_results(kind, j)
        sched = j.get("schedule", "manual") or "manual"
        interval = expected_interval_days(sched)
        age = (now - r["last_success"]) / 86400 if r["last_success"] else None
        limit = None if interval is None else max(interval, 1) + max(0, int(cfg.get("stale_days", 2)) - 1)
        # (its timer switched off on purpose: not "overdue" every day)
        off = bool(j.get("health_off")) or (j.get("timer_enabled") is False and not j.get("converting"))      # ✅ What's Checked: left out of overdue alerts and reports
        # a job that hasn't had its first scheduled run yet is new, not overdue
        new = age is None and r["last_time"] is None and bool(j.get("created")) and limit is not None and \
            now - j["created"] < limit * 86400
        stale = not off and not new and limit is not None and (age is None or age > limit)
        # (a first copy that takes days isn't overdue while it runs — only if its script is really alive)
        running = script_running_since(str(ROOT_LIB_DIR / f"{br_unit_base(j)}.sh") if kind == "backrest" else
                                       str(backup_script_path(kind, j["name"]))) if stale else None
        # (a week at most: past that it may be stuck, and this is the only thing that would say so)
        stale = stale and (running is None or now - running > 7 * 86400)
        # (its script, service or timer left empty by a power cut: it doesn't run, also when its last backup is from yesterday)
        broken = next((emptied_text(x) for x in emptied if x["job"] is j and x["main"] and not x["secret"]), "")
        stale = stale or bool(broken and not off)
        key = f"{kind}:{j['name']}"
        sz = sizes.get(key) or {}
        rows.append({"kind": "restic (Backrest)" if kind == "backrest" else kind, "kind_raw": kind,
                     "name": j.get("plan_id") or j["name"], "job": j, "schedule": sched, "age": age, "stale": stale,
                     "new": new, "running": running, "broken": broken,
                     "last_ok": r["last_ok"], "last_time": r["last_time"], "last_success": r["last_success"],
                     "needs_repair": r.get("needs_repair", False), "off": off, "warned": r.get("warned", False),
                     "check": " · ".join(x for x in (last_check_result(kind, j), last_drill_result(kind, j)) if x),
                     "size": sz.get("bytes"), "growth": size_growth(sz), "key": key})
    return rows


