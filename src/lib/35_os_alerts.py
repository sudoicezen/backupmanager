# --- OS ERROR ALERTS → DISCORD ---
OS_ALERTS_UNIT = "backupmanager-os-alerts"
OS_ALERTS_SCRIPT = SCRIPTS_DIR / "os-alerts.sh"
OS_ALERTS_STATE = CONFIG_DIR / "os-alerts"
OS_ALERTS_DEFAULTS = {"enabled": False, "interval": 15, "journal": True, "failed_units": True, "disk_pct": 90,
                      "zfs": True, "ignore": "", "webhook": ""}

OS_ALERTS_TEMPLATE = r"""#!/usr/bin/env bash
# backupmanager: OS error alerts to Discord (generated — change it on System → OS Error Alerts)
WEBHOOK="@@WEBHOOK@@"
@@BMTAG@@
STATE_DIR="@@STATE_DIR@@"
CHECK_JOURNAL=@@JOURNAL@@
CHECK_UNITS=@@UNITS@@
DISK_PCT=@@DISK@@
CHECK_ZFS=@@ZFS@@
IGNORE_RE="@@IGNORE@@"
HOST=$(hostname)
mkdir -p "$STATE_DIR"
MSG=()

add() { MSG+=("$1"); }

if [[ "$CHECK_JOURNAL" == 1 ]]; then
    CUR="$STATE_DIR/journal.cursor"
    if [[ ! -s "$CUR" ]]; then
        # First run: start from now, don't replay old history.
        journalctl --system -n 1 -q --cursor-file="$CUR" >/dev/null 2>&1
    else
        OUT=$(journalctl --system -p err..emerg -q -o short-iso --no-pager --cursor-file="$CUR" 2>/dev/null)
        [[ -n "$IGNORE_RE" ]] && OUT=$(grep -viE "$IGNORE_RE" <<< "$OUT")
        OUT=$(grep -v '^$' <<< "$OUT")
        if [[ -n "$OUT" ]]; then
            N=$(wc -l <<< "$OUT")
            add "**$N new error(s) in the system log:**"
            add "$(tail -n 12 <<< "$OUT" | cut -c1-180)"
        fi
    fi
fi

if [[ "$CHECK_UNITS" == 1 ]]; then
    NOW=$( { systemctl --failed --no-legend --plain 2>/dev/null | awk '{print "system: " $1}';
             systemctl --user --failed --no-legend --plain 2>/dev/null | awk '{print "user: " $1}'; } | sort)
    OLD=$(cat "$STATE_DIR/failed-units" 2>/dev/null)
    NEW=$(comm -13 <(echo "$OLD") <(echo "$NOW") | grep -v '^$')
    echo "$NOW" > "$STATE_DIR/failed-units"
    if [[ -n "$NEW" ]]; then
        add "**Service(s) failed:**"
        add "$NEW"
    fi
fi

if [[ "$DISK_PCT" -gt 0 ]]; then
    FULL=$(df -P -x tmpfs -x devtmpfs -x squashfs -x overlay -x efivarfs 2>/dev/null | awk -v t="$DISK_PCT" \
        'NR>1 { gsub("%","",$5); if ($5+0 >= t) print $6 " is " $5 "% full" }')
    TODAY=$(date +%F)
    while IFS= read -r line; do
        [[ -z "$line" ]] && continue
        KEY=$(echo "$line" | md5sum | cut -c1-12)
        if [[ "$(cat "$STATE_DIR/disk-$KEY" 2>/dev/null)" != "$TODAY" ]]; then   # once a day per disk
            add "**Disk almost full:** $line"
            echo "$TODAY" > "$STATE_DIR/disk-$KEY"
        fi
    done <<< "$FULL"
fi

if [[ "$CHECK_ZFS" == 1 ]] && command -v zpool >/dev/null 2>&1; then
    Z=$(zpool status -x 2>/dev/null)
    if [[ -n "$Z" && "$Z" != "all pools are healthy" && "$Z" != "no pools available" ]]; then
        SIG=$(echo "$Z" | md5sum | cut -c1-12)
        if [[ "$(cat "$STATE_DIR/zfs.sig" 2>/dev/null)" != "$SIG" ]]; then
            add "**ZFS pool problem:**"
            add "$(head -n 12 <<< "$Z")"
            echo "$SIG" > "$STATE_DIR/zfs.sig"
        fi
    else
        rm -f "$STATE_DIR/zfs.sig"
    fi
fi

if [[ "$1" == "--test" ]]; then
    MSG=("This is a test message from backupmanager's OS error alerts on $HOST.")
fi
if [[ "$1" == "--dry-run" ]]; then
    printf '%s\n' "${MSG[@]:-Nothing to report.}"
    exit 0
fi
[[ ${#MSG[@]} -eq 0 ]] && exit 0
TEXT=$(printf '%s\n' "${MSG[@]}" | head -c 1800)
if [[ -n "$WEBHOOK" ]]; then
    PAYLOAD=$(python3 -c 'import json,sys; t=sys.stdin.read(); print(json.dumps({"embeds":[{"title":"🚨 OS alert on '"$HOST"'","description":t,"color":15158332}]}))' <<< "$TEXT")
    curl -fsS -m 20 -H "Content-Type: application/json" -d "$(bm_tag "$PAYLOAD")" "$WEBHOOK" >/dev/null
fi
# ntfy / Gotify / email too (whatever is set up under Notifications)
[[ -f "@@BMBIN@@" ]] && "@@BMPY@@" "@@BMBIN@@" --notify "🚨 OS alert on $HOST" 15158332 "$TEXT" "OS error alerts" "$HOST" >/dev/null 2>&1
exit 0
"""


def os_alerts_settings(state: dict) -> dict:
    return {**OS_ALERTS_DEFAULTS, **(state.get("os_alerts") or {})}


def journal_readable() -> bool:
    """Can this user read the system journal (not just their own)?"""
    rc, out = _run_quiet(["journalctl", "--system", "-n", "1", "-q", "--no-pager"], timeout=10)
    return rc == 0 and "insufficient permissions" not in out.lower() and "not seeing messages" not in out.lower()


def write_os_alerts_script(state: dict) -> Path:
    cfg = os_alerts_settings(state)
    webhook = (state.get("discord_webhook", "") if notify_forced(state)
               else (cfg["webhook"] or state.get("discord_webhook", ""))).strip()
    ignore = "|".join(p.strip() for p in cfg["ignore"].split(",") if p.strip())
    script = (OS_ALERTS_TEMPLATE.replace("@@WEBHOOK@@", _bash_dq(webhook))
              .replace("@@BMTAG@@", bm_tag_bash("OS error alerts", "system journal & disks"))
              .replace("@@STATE_DIR@@", _bash_dq(str(OS_ALERTS_STATE)))
              .replace("@@JOURNAL@@", "1" if cfg["journal"] else "0")
              .replace("@@UNITS@@", "1" if cfg["failed_units"] else "0")
              .replace("@@DISK@@", str(int(cfg["disk_pct"] or 0)))
              .replace("@@ZFS@@", "1" if cfg["zfs"] else "0")
              .replace("@@IGNORE@@", _bash_dq(ignore))
              .replace("@@BMBIN@@", _bash_dq(str(CFGBAK_JOB_BIN)))
              .replace("@@BMPY@@", _bash_dq(str(VENV_PYTHON) if VENV_PYTHON.exists() else "python3")))
    install_job_script_copy()
    SYSTEMD_USER_DIR.mkdir(parents=True, exist_ok=True)
    SCRIPTS_DIR.mkdir(parents=True, exist_ok=True)
    OS_ALERTS_SCRIPT.write_text(script)
    OS_ALERTS_SCRIPT.chmod(0o755)
    return OS_ALERTS_SCRIPT


def apply_os_alerts(state: dict) -> tuple[bool, str]:
    cfg = os_alerts_settings(state)
    timer = SYSTEMD_USER_DIR / f"{OS_ALERTS_UNIT}.timer"
    service = SYSTEMD_USER_DIR / f"{OS_ALERTS_UNIT}.service"
    if not cfg["enabled"]:
        run_systemctl_user("disable", "--now", timer.name)
        for f in (timer, service):
            f.unlink(missing_ok=True)
        run_systemctl_user("daemon-reload")
        return True, "OS error alerts are off."
    nc = notify_cfg(state)
    if not ((cfg["webhook"] or state.get("discord_webhook", "")).strip() or nc.get("ntfy_url") or
            nc.get("gotify_url") or nc.get("email_to") or notify_secrets().get("webhook_url")):
        return False, ("Set up somewhere to send them first: a Discord webhook (here, or the global one), or ntfy / "
                       "Gotify / email under 🔔 Notifications.")
    write_os_alerts_script(state)
    SYSTEMD_USER_DIR.mkdir(parents=True, exist_ok=True)
    service.write_text(f"""[Unit]
Description=backupmanager: OS error alerts

[Service]
Type=oneshot
ExecStart={OS_ALERTS_SCRIPT}
""")
    timer.write_text(f"""[Unit]
Description=backupmanager: check for OS errors every {cfg['interval']} min

[Timer]
OnBootSec=3min
OnUnitActiveSec={int(cfg['interval'])}min

[Install]
WantedBy=timers.target
""")
    run_systemctl_user("daemon-reload")
    ok, out = run_systemctl_user("enable", "--now", timer.name)
    return ok, (f"OS error alerts on: checking every {cfg['interval']} min." if ok else f"Timer didn't start: {out}")


_NOTIFY_STATE: dict = {}      # the loaded settings, for script builders that only get a job


def notify_forced(state: dict | None = None) -> bool:
    """🔒 Universal override: every system sends to the one global webhook; jobs' own webhooks are ignored."""
    st = state if state is not None else _NOTIFY_STATE
    return bool((st.get("notify") or {}).get("force_global")) and bool((st.get("discord_webhook") or "").strip())


def job_webhook(state: dict, job: dict) -> str:
    """A job's own Discord webhook if it has one; 'off' silences that job; otherwise the global one. With the
    universal override on, always the global one."""
    if notify_forced(state):
        return state.get("discord_webhook", "").strip()
    own = (job.get("webhook") or "").strip()
    if own.lower() == "off":
        return ""
    return own or state.get("discord_webhook", "")


def regenerate_alert_scripts(state: dict, root_ok: bool) -> list[str]:
    """Rewrite every generated script so it uses the current webhook choice and source headers.
    Root-owned ones (Backrest plans, their checks, root cron syncs) only when root_ok (cached sudo)."""
    _remember_state(state)
    notes, skipped = [], 0
    n = 0
    for j in state.get("syncs", []):
        if j.get("trigger") == "cron-root" and not root_ok:
            skipped += 1
            continue
        ok, _m = apply_sync_job(state, j)
        n += ok
    for j in state.get("restic_jobs", []):
        ok, _m = generate_restic_backup_files(j, state)
        n += ok
    for j in state.get("backup_jobs", []):
        ok, _m = generate_engine_backup_files(j, state)
        n += ok
    for j in state.get("restic_jobs", []):
        if j.get("check"):
            ok, _m, _p = install_check("restic", j, state)
            n += ok
    for j in state.get("backrest_jobs", []):
        if j.get("check"):
            if not root_ok:
                skipped += 1
                continue
            ok, _m, _p = install_check("backrest", j, state)
            n += ok
    for j in state.get("backup_jobs", []):
        if j.get("check"):
            ok, _m, _p = install_check(j.get("engine", "borg"), j, state)
            n += ok
    if root_ok:
        for j in state.get("backrest_jobs", []):
            ok, _m = install_br_job(j, None)
            n += ok
        dh = ROOT_LIB_DIR / f"{DISK_HEALTH_UNIT}.sh"
        if subprocess.run(["sudo", "-n", "test", "-f", str(dh)], capture_output=True).returncode == 0:
            ok, _m = _sudo_install_file(disk_health_script(state), dh, "0700")
            n += ok
    else:
        skipped += len(state.get("backrest_jobs", []))
    if OS_ALERTS_SCRIPT.exists():
        write_os_alerts_script(state)
        n += 1
    notes.append(f"Rewrote {n} script(s).")
    if skipped:
        notes.append(f"{skipped} root-owned script(s) weren't changed (no sudo) — 🔄 Apply to All Jobs Now does them.")
    return notes


def clear_job_webhooks(state: dict) -> int:
    """🧹 Remove every job's own Discord webhook (they then use the global one)."""
    n = 0
    for key in ("syncs", "restic_jobs", "backup_jobs", "backrest_jobs", "cfgbak_jobs"):
        for j in state.get(key, []):
            if (j.get("webhook") or "").strip():
                j["webhook"] = ""
                n += 1
    osa = state.get("os_alerts") or {}
    if (osa.get("webhook") or "").strip():
        osa["webhook"] = ""
        n += 1
    return n


WEBHOOK_FIELD_HINT = ("Discord webhook for this job only (optional): empty = the global webhook from Global Sync "
                      "Settings, 'off' = no Discord messages for this job.")


def webhook_problem(value: str) -> str | None:
    v = (value or "").strip()
    if not v or v.lower() == "off":
        return None
    if not re.match(r"^https://(discord(app)?\.com|ptb\.discord\.com|canary\.discord\.com)/api/webhooks/\d+/\S+$", v):
        return "That doesn't look like a Discord webhook URL (https://discord.com/api/webhooks/…), or type 'off'."
    return None


def sync_tool_label(job: dict) -> str:
    """Which program does the copying: rclone sync / bisync / copy, or rsync."""
    if job.get("tool") == "rsync":
        return "rsync" + (" --delete" if job.get("mode", "oneway") == "oneway" else "")
    return {"bisync": "rclone bisync", "copy": "rclone copy"}.get(job.get("mode"), "rclone sync")


def nav_location(view_id: str, via_cat: str | None = None) -> str:
    """'Sync & Cloud › Remotes & Discovery' — shown next to the Menu button."""
    in_via = via_cat and any(v == view_id for _, v in CATEGORY_UTILITIES.get(via_cat, []))
    cat = via_cat if in_via else VIEW_TO_CATEGORY.get(view_id, "")
    cat_label = dict((c, l) for l, c in MENU_CATEGORIES).get(cat, "")
    tool_label = dict((v, l) for l, v in CATEGORY_UTILITIES.get(cat, [])).get(view_id) or \
        SUB_VIEW_LABELS.get(view_id, view_id)
    return top_bar_text(f"{cat_label} › {short_tool_label(cat_label, tool_label)}")


def top_bar_text(t: str) -> str:
    """Text for the one-row top bar: without U+FE0F, which turns a narrow symbol (⚙ ☁ ℹ) into a wide emoji in many
    terminals but not in this program's measuring — that mismatch notched the boxes."""
    return t.replace("\ufe0f", "").replace("☰", "≡")



