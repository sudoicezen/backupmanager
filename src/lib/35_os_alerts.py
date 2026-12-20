# --- OS ERROR ALERTS → DISCORD ---
OS_ALERTS_UNIT = "backupmanager-os-alerts"
OS_ALERTS_SCRIPT = SCRIPTS_DIR / "os-alerts.sh"
OS_ALERTS_STATE = CONFIG_DIR / "os-alerts"
OS_ALERTS_DEFAULTS = {"enabled": False, "interval": 15, "journal": True, "failed_units": True, "disk_pct": 90,
                      "zfs": True, "ignore": "", "alert": "", "alert_extras": True}

OS_ALERTS_TEMPLATE = r"""#!/usr/bin/env bash
# backupmanager: OS error alerts to Discord (generated — change it on System → OS Error Alerts)
WEBHOOK=@@WEBHOOK@@
@@BMTAG@@
STATE_DIR="@@STATE_DIR@@"
CHECK_JOURNAL=@@JOURNAL@@
CHECK_UNITS=@@UNITS@@
DISK_PCT=@@DISK@@
CHECK_ZFS=@@ZFS@@
IGNORE=@@IGNORE@@
HOST=$(uname -n)
mkdir -p "$STATE_DIR"
REAL_STATE="$STATE_DIR"
# (what was seen counts only once it was said: worked out on a copy, put in place when at least one service took it. A
# pool that broke while the internet was away was never reported. A preview never puts it in place.)
# The copy is kept in memory (your session's own folder) where there is one: on a full disk - one of the things to report -
# nothing could be written, and the check ended before it looked at anything.
RUN="${XDG_RUNTIME_DIR:-/run/user/$UID}"
SPARE=""   # what was said while the disk was full, until it can be written to your settings folder again
[[ -d "$RUN" && -O "$RUN" && -w "$RUN" ]] && SPARE="$RUN/backupmanager-os-alerts-$(cksum <<< "$REAL_STATE" | cut -d' ' -f1)" || RUN=""
FROM="$REAL_STATE"
[[ -n "$SPARE" && -d "$SPARE" ]] && FROM="$SPARE"
WORK=""
for D in "$RUN" "$REAL_STATE" "${TMPDIR:-/tmp}"; do
    [[ -n "$D" && -d "$D" ]] || continue
    find "$D" -maxdepth 1 -name '.new-bm-os-alerts-*' -type d -user "$UID" -mmin +120 -exec rm -rf -- {} + 2>/dev/null
    W=$(mktemp -d "$D/.new-bm-os-alerts-XXXXXX" 2>/dev/null) || continue
    [[ -z "$WORK" ]] || rm -rf -- "$WORK"
    WORK="$W"
    # (a folder can often still be made on a full disk, but the copies in it are empty: what was told is told again, and
    # the whole log counts as new. Then the next place)
    find "$FROM" -maxdepth 1 -type f ! -name '.*' -exec cp -a -t "$WORK" -- {} + 2>/dev/null && break
done
[[ -n "$WORK" ]] || { echo "No folder to work in (is every disk full?)"; exit 1; }
trap 'rm -rf -- "$WORK"' EXIT
export TMPDIR="$WORK"   # (bash keeps long texts in a file there)
STATE_DIR="$WORK"
keep_in() {   # keep_in FOLDER: what was seen, each file swapped in whole
    local F T="$1/.tmp-$$"
    mkdir -p -- "$1" 2>/dev/null || return 1
    for F in "$STATE_DIR"/*; do
        [[ -f "$F" ]] || continue
        cmp -s -- "$F" "$1/${F##*/}" && continue
        { cp -- "$F" "$T" && mv -f -- "$T" "$1/${F##*/}"; } 2>/dev/null || { rm -f -- "$T"; return 1; }
    done
    [[ -e "$STATE_DIR/zfs.sig" ]] || rm -f -- "$1/zfs.sig"
}
said() {
    if keep_in "$REAL_STATE"; then [[ -z "$SPARE" ]] || rm -rf -- "$SPARE"
    elif [[ -n "$SPARE" ]]; then keep_in "$SPARE" || rm -rf -- "$SPARE"; fi
}
# fit BYTES: as many lines as there's room for, then how many more there were
fit() { cut -c1-160 | LC_ALL=C awk -v m="$1" '{ if (!n && u + length($0) + 1 <= m) { print; u += length($0) + 1 } else n++ } END { if (n) print "... and " n " more" }'; }
# (what is broken comes first, the log last and only in the room that's left: a message holds 1800 bytes, and a dying disk's
# log lines pushed out the pool that had just gone bad - which then counted as told)
MSG=(); LOGN=0; LOGS=""

add() { MSG+=("$1"); }

if [[ "$CHECK_JOURNAL" == 1 ]]; then
    CUR="$STATE_DIR/journal.cursor"
    if [[ ! -s "$CUR" ]]; then
        # First run: start from now, don't replay old history.
        journalctl --system -n 1 -q --cursor-file="$CUR" >/dev/null 2>&1
    else
        OUT=$(journalctl --system -p err..emerg -q -o short-iso --no-pager --cursor-file="$CUR" 2>/dev/null)
        # (your words as they are, one a line: as a pattern, "[drm" was an error that hid every line)
        if [[ -n "$IGNORE" ]]; then
            LEFT=$(grep -aviF -e "$IGNORE" <<< "$OUT")
            [[ $? -le 1 ]] && OUT="$LEFT"
        fi
        OUT=$(grep -v '^$' <<< "$OUT")
        if [[ -n "$OUT" ]]; then
            LOGN=$(wc -l <<< "$OUT")
            LOGS=$(tail -n 12 <<< "$OUT" | cut -c1-180)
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
        add "$(fit 450 <<< "$NEW")"
    fi
fi

if [[ "$DISK_PCT" -gt 0 ]]; then
    # (its own columns: a share with a space in its name moved them; a share that's gone never holds this up)
    FULL=$(timeout 60 df --output=pcent,target -x tmpfs -x devtmpfs -x squashfs -x overlay -x efivarfs -x iso9660 -x udf -x erofs 2>/dev/null | awk -v t="$DISK_PCT" \
        'NR>1 { p=$1; sub("%","",p); sub(/^ *[^ ]+ /,""); if (p+0 >= t) print $0 " is " p "% full" }')
    TODAY=$(date +%F)
    NEW=""
    while IFS= LC_ALL=C read -r line; do
        [[ -z "$line" ]] && continue
        KEY=$(echo "${line% is *}" | md5sum | cut -c1-12)
        if [[ "$(cat "$STATE_DIR/disk-$KEY" 2>/dev/null)" != "$TODAY" ]]; then   # once a day per disk
            NEW+="**Disk almost full:** $line"$'\n'
            echo "$TODAY" > "$STATE_DIR/disk-$KEY"
        fi
    done <<< "$FULL"
    [[ -n "$NEW" ]] && add "$(fit 400 <<< "${NEW%$'\n'}")"
fi

if [[ "$CHECK_ZFS" == 1 ]] && command -v zpool >/dev/null 2>&1; then
    Z=$(zpool status -x 2>/dev/null)
    if [[ -n "$Z" && "$Z" != "all pools are healthy" && "$Z" != "no pools available" ]]; then
        # (without how far a resilver or scrub has come: that changes all the time, and each check said it again)
        SIG=$(awk '/^ *[a-z]+:/ { s = ($0 ~ /^ *(scan|remove|expand|checkpoint):/) } !s' <<< "$Z" | md5sum | cut -c1-12)
        if [[ "$(cat "$STATE_DIR/zfs.sig" 2>/dev/null)" != "$SIG" ]]; then
            # (first each pool with its state: the details hold only the first one)
            POOLS=$(awk '/^ *pool:/ { p = $2 } /^ *state:/ { print p ": " $2 }' <<< "$Z")
            MSG=("**ZFS pool problem:**" "$( { [[ $(wc -l <<< "$POOLS") -gt 1 ]] && printf '%s\n' "$POOLS"; head -n 12 <<< "$Z"; } | fit 600)" "${MSG[@]}")
            echo "$SIG" > "$STATE_DIR/zfs.sig"
        fi
    else
        rm -f "$STATE_DIR/zfs.sig"
    fi
fi

if [[ "$1" == "--test" ]]; then
    MSG=("This is a test message from backupmanager's OS error alerts on $HOST."); LOGN=0
fi
if [[ "$LOGN" -gt 0 ]]; then
    add "**$LOGN new error(s) in the system log:**"
    ROOM=$(( 1790 - $(printf '%s\n' "${MSG[@]}" | wc -c) ))
    add "$(LC_ALL=C awk -v m="$ROOM" '{ l[NR] = $0 } END { i = NR; while (i > 0 && u + length(l[i]) + 1 <= m) { u += length(l[i]) + 1; i-- } for (i++; i <= NR; i++) print l[i] }' <<< "$LOGS")"
fi
if [[ "$1" == "--dry-run" ]]; then
    printf '%s\n' "${MSG[@]:-Nothing to report.}"
    exit 0
fi
[[ ${#MSG[@]} -eq 0 ]] && { said; exit 0; }
GOT=0
TEXT=$(printf '%s\n' "${MSG[@]}" | head -c 1800)
if [[ -n "$WEBHOOK" ]]; then
    PAYLOAD=$(python3 -I -c 'import json,sys; t=sys.stdin.buffer.read().decode("utf-8","replace"); print(json.dumps({"embeds":[{"title":"🚨 OS alert on '"$HOST"'","description":t,"color":15158332}]}))' <<< "$TEXT")
    curl -fsS --retry 7 --retry-max-time 240 --retry-all-errors --proto =https --proto-redir =https -m 20 -H "Content-Type: application/json" -d "$(bm_tag "$PAYLOAD")" -K <(printf 'url = "%s"\n' "$WEBHOOK") >/dev/null && GOT=1
fi
# ntfy / Gotify / email too (whatever is set up under Notifications)
@@EXTRAS@@@@ALERT@@
[[ "${BM_AR:-}" == 0 || ( -z "$WEBHOOK" && "${BM_AR:-}" == 5 ) ]] && GOT=1
[[ "$1" == "--test" ]] && { (( GOT )); exit; }
(( GOT )) && { said; exit 0; }
echo "Nobody could be told (no service took it) - tried again at the next check"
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
    ignore = "\n".join(p.strip() for p in str(cfg["ignore"] or "").split(",") if p.strip())
    script = (OS_ALERTS_TEMPLATE.replace("@@WEBHOOK@@", job_webhook_bash(state, cfg))
              .replace("@@EXTRAS@@", "" if job_extras(state, cfg) else "false && ")
              .replace("@@BMTAG@@", bm_tag_bash("OS error alerts", "system journal & disks"))
              .replace("@@STATE_DIR@@", _bash_dq(str(OS_ALERTS_STATE)))
              .replace("@@JOURNAL@@", "1" if cfg["journal"] else "0")
              .replace("@@UNITS@@", "1" if cfg["failed_units"] else "0")
              .replace("@@DISK@@", str(int(cfg["disk_pct"] or 0)))
              .replace("@@ZFS@@", "1" if cfg["zfs"] else "0")
              .replace("@@ALERT@@", alert_call_bash('"🚨 OS alert on $HOST" 15158332 "$TEXT" "OS error alerts" "$HOST"',
                                                     "BM_CHECKIN=0 "))
              .replace("@@BMPY@@", _bash_dq(app_python()))
              .replace("@@IGNORE@@", shlex.quote(ignore)))     # (last: your own words are never filled in further)
    install_job_script_copy()
    SYSTEMD_USER_DIR.mkdir(parents=True, exist_ok=True)
    SCRIPTS_DIR.mkdir(parents=True, exist_ok=True)
    put_file(OS_ALERTS_SCRIPT, script, 0o755)
    return OS_ALERTS_SCRIPT


def os_alerts_go_to(state: dict, cfg: dict) -> list[str]:
    """Where OS error alerts arrive with these settings ([] = nowhere)."""
    ch = job_channel(state, cfg)
    out = [f"Discord webhook '{ch}'"] if ch else []
    if job_extras(state, cfg):
        nc, sec = notify_cfg(state), notify_secrets()
        out += [n for n, on in (("desktop", nc.get("desktop")), ("ntfy", nc.get("ntfy_url")),
                                ("Gotify", nc.get("gotify_url")), ("email", nc.get("email_to")),
                                ("the JSON webhook", sec.get("webhook_url")), ("Apprise", sec.get("apprise_urls"))) if on]
    return out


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
    if not os_alerts_go_to(state, cfg):
        return False, ("Set up somewhere to send them first: a Discord webhook or ntfy / Gotify / email under "
                       "🔔 Notifications — and pick it here.")
    write_os_alerts_script(state)
    SYSTEMD_USER_DIR.mkdir(parents=True, exist_ok=True)
    put_file(service, f"""[Unit]
Description=backupmanager: OS error alerts

[Service]
Type=oneshot
ExecStart={OS_ALERTS_SCRIPT}
""", None)
    put_file(timer, f"""[Unit]
Description=backupmanager: check for OS errors every {cfg['interval']} min

[Timer]
OnBootSec=3min
OnUnitActiveSec={int(cfg['interval'])}min

[Install]
WantedBy=timers.target
""", None)
    run_systemctl_user("daemon-reload")
    ok, out = run_systemctl_user("enable", "--now", timer.name)
    return ok, (f"OS error alerts on: checking every {cfg['interval']} min." if ok else f"Timer didn't start: {out}")


_NOTIFY_STATE: dict = {}      # the loaded settings, for script builders that only get a job

# --- 💬 Discord channels: named webhooks, set up once on the Notifications page ---
# Each channel's webhook URL lives in its own private file (mode 0600) that the generated scripts read when they
# run — the URL is never written into a script. _default.url is a copy of the default channel's URL: jobs set to
# "use the default" read that one, so changing the default (or a channel's URL) needs no script rewrites.
DISCORD_CHANNELS_DIR = CONFIG_DIR / "discord-channels"
DEFAULT_CHANNEL_FILE = DISCORD_CHANNELS_DIR / "_default.url"
ALERT_JOB_KINDS = (("syncs", "Sync job"), ("restic_jobs", "Restic backup"), ("backup_jobs", "Backup job"),
                   ("backrest_jobs", "Backrest plan"), ("cfgbak_jobs", "Config backup"))


def _write_private(path: Path, text: str) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    with contextlib.suppress(OSError):
        path.parent.chmod(0o700)
    put_file(path, text.strip() + "\n")


def write_default_channel_file(state: dict) -> None:
    """Keep _default.url in step with the default channel (absent = no default: those jobs send no Discord)."""
    url = channel_url(default_channel(state))
    if url:
        _write_private(DEFAULT_CHANNEL_FILE, url)
    else:
        DEFAULT_CHANNEL_FILE.unlink(missing_ok=True)


def save_channel(state: dict, name: str, url: str, make_default: bool | None = None) -> str:
    """Add a channel (or change its URL). Returns its name. make_default: None = the first one becomes the default;
    False = never (you said so: every job without its own would have sent there)."""
    name = channel_slug(name)
    _write_private(channel_file(name), url)
    n = state.setdefault("notify", {})
    new = name not in (n.get("channels") or [])
    if new:
        n["channels"] = list(n.get("channels") or []) + [name]
    if make_default or (make_default is None and new and not default_channel(state)):
        n["default_channel"] = name          # the first channel becomes the default
    write_default_channel_file(state)
    _remember_state(state)
    return name


def channel_followers(state: dict, name: str) -> list[str]:
    """The jobs that send to this channel only because it's the default one."""
    return [_target_name(k, j) for k, _l, j in alert_targets(state) if j.get("alert") != name and job_channel(state, j) == name]


def _target_name(key: str, job: dict) -> str:
    return str(job.get("label") or job.get("plan_id") or job.get("name") or job.get("id") or
               ("OS error alerts" if key == "os_alerts" else key))


def remove_channel(state: dict, name: str, then: str = "") -> int:
    """Forget a channel; jobs that sent to it go back to the default. Returns how many jobs that was.
    then: the channel that's the default from now on, when this one was."""
    n = state.setdefault("notify", {})
    n["channels"] = [c for c in n.get("channels") or [] if c != name]
    if n.get("default_channel") == name:
        n["default_channel"] = then if then in n["channels"] else ""
    channel_file(name).unlink(missing_ok=True)
    moved = 0
    for _key, _label, j in alert_targets(state):
        if j.get("alert") == name:
            j["alert"] = ""
            moved += 1
    write_default_channel_file(state)
    _remember_state(state)
    return moved


def alert_targets(state: dict) -> list[tuple[str, str, dict]]:
    """Everything that can send alerts: (state key, kind label, the job's settings)."""
    out = [(key, label, j) for key, label in ALERT_JOB_KINDS for j in state.get(key, [])]
    if state.get("os_alerts"):
        out.append(("os_alerts", "OS error alerts", state["os_alerts"]))
    return out


def job_webhook_bash(state: dict, job: dict) -> str:
    """For a generated script (one of yours — root's jobs use the 📮 outbox): reads the channel's URL from its
    private file when the script runs."""
    a = (job.get("alert") or "").strip()
    if a == "off":
        return '""'
    f = channel_file(a) if a and a in discord_channels(state) else DEFAULT_CHANNEL_FILE
    return f'"$(cat {shlex.quote(str(f))} 2>/dev/null)"'


def default_webhook_bash() -> str:
    return f'"$(cat {shlex.quote(str(DEFAULT_CHANNEL_FILE))} 2>/dev/null)"'


def alert_choice_label(state: dict, job: dict) -> str:
    a = (job.get("alert") or "").strip()
    if a == "off":
        return "🔕 off"
    ch = job_channel(state, job)
    where = f"webhook '{ch}'" if ch else "no Discord webhook"
    return (where if a and a in discord_channels(state) else f"default ({where})") + \
        (" + other services" if job_extras(state, job) else "")


def alert_options(state: dict) -> list[tuple[str, str]]:
    d = default_channel(state)
    return ([(f"Use the universal webhook ({repr(d) if d else 'none set up yet'})", ""),
             ("🔕 Off — no alerts for this job (only when it stops running at all: Notifications › Advanced)", "off")]
            + [(f"💬 Its own webhook: '{c}'", c) for c in discord_channels(state) if c != d])


def alert_fields(state: dict, job: dict | None, what: str = "this job") -> list[dict]:
    """The two form fields every job editor shows: where its alerts go."""
    job = job or {}
    cur = job.get("alert", "")
    return [
        {"kind": "select", "id": "alert", "label": f"Alerts for {what} (Discord webhooks are set up on "
                                                   "🔔 Notifications › 💬 Discord Webhooks):",
         "options": alert_options(state),
         "value": cur if cur in ("off",) + tuple(c for c in discord_channels(state) if c != default_channel(state))
         else ""},
        {"kind": "checkbox", "id": "alert_extras", "value": job.get("alert_extras", True) is not False,
         "label": "Also send to email / ntfy / other services — the ones set up on the Notifications page"},
        {"kind": "select", "id": "alert_repeat", "label": "When it keeps failing:", "options": ALERT_REPEATS,
         "value": job.get("alert_repeat", "hourly") if job.get("alert_repeat") in ("hourly", "once", "always")
         else "hourly"},
    ]


def apply_alert_values(job: dict, v: dict) -> None:
    job["alert"] = str(v.get("alert") or "")
    job["alert_extras"] = bool(v.get("alert_extras", True))
    if v.get("alert_repeat") in ("hourly", "once", "always"):
        job["alert_repeat"] = v["alert_repeat"]
    job.pop("webhook", None)


def migrate_alert_channels(state: dict) -> bool:
    """Older versions: one global webhook URL plus raw URLs per job. Turn them into named channels once (the
    URLs move into the private channel files) and point each job at its channel. True = something changed.
    Kept on purpose (owner, 2026-12-14): a config backup made before 2026.12.08.64 brings the old shape back on
    restore — without this, its jobs' alerts would point at nothing and the addresses sit in state.json."""
    n = state.setdefault("notify", {})
    chans = n.setdefault("channels", [])
    by_url = {channel_url(c): c for c in chans}
    changed = False

    def name_for(url: str, want: str) -> str:
        if url in by_url:
            return by_url[url]
        base = channel_slug(want) or "channel"
        name, i = base, 2
        while name in chans:
            name, i = f"{base}-{i}", i + 1
        _write_private(channel_file(name), url)
        chans.append(name)
        by_url[url] = name
        return name

    g = (state.pop("discord_webhook", "") or "").strip()
    if g.startswith("http"):
        nm = name_for(g, "main")
        if not n.get("default_channel"):
            n["default_channel"] = nm
        changed = True
    forced = bool(n.pop("force_global", False))
    for _key, _label, j in alert_targets(state):
        for m in [j] + list(j.get("merged_plans") or []):
            if "webhook" not in m:
                continue
            w = (m.pop("webhook") or "").strip()
            changed = True
            if m is not j:
                continue
            if forced:
                j["alert"] = ""
            elif w.lower() == "off":
                j["alert"] = "off"
            elif w.startswith("http"):
                j["alert"] = name_for(w, j.get("label") or j.get("name") or j.get("id") or "job")
            else:
                j.setdefault("alert", "")
    if changed:
        n["scripts_need_update"] = True         # the app rewrites the scripts so the URLs leave them
        write_default_channel_file(state)
    return changed


def regenerate_alert_scripts(state: dict, root_ok: bool) -> list[str]:
    """Rewrite every generated script so it uses the current webhook choice and source headers.
    Root-owned ones (Backrest plans, their checks, root cron syncs) only when root_ok (cached sudo)."""
    _remember_state(state)
    notes, skipped = [], 0

    each = _try_files
    n = 0
    for j in state.get("syncs", []):
        if j.get("trigger") == "cron-root" and not root_ok:
            skipped += 1
            continue
        ok, _m = each(f"sync {j.get('label') or j.get('id')}", apply_sync_job, state, j)
        n += ok
        if not ok:
            notes.append(f"⚠️ {_m}")
    for j in state.get("restic_jobs", []):
        ok, _m = each(j.get("name"), generate_restic_backup_files, j, state)
        n += ok
        if not ok:
            notes.append(f"⚠️ {_m}")
    for j in state.get("backup_jobs", []):
        ok, _m = each(j.get("name"), generate_engine_backup_files, j, state)
        n += ok
        if not ok:
            notes.append(f"⚠️ {_m}")
    for j in state.get("pbs_jobs", []):   # (two that shared one name on the server: the later one gets its own)
        if not j.get("backup_id") and (own := pbs_own_id(state["pbs_jobs"], j)):
            j["backup_id"] = own
    for j in state.get("pbs_jobs", []):   # (never rewritten before: disks mounted inside their folders were skipped)
        ok, _m = each(f"Proxmox job {j.get('name')}", install_pbs_job, j)
        n += ok
        if not ok:
            notes.append(f"⚠️ {_m}")
    for j in state.get("restic_jobs", []):
        if j.get("check"):
            ok, _m = each(f"check of {j.get('name')}", install_check, "restic", j, state)
            n += ok
            if not ok:
                notes.append(f"⚠️ {_m}")
    for j in state.get("backrest_jobs", []):
        if j.get("check"):
            if not root_ok:
                skipped += 1
                continue
            ok, _m = each(f"check of {j.get('name')}", install_check, "backrest", j, state)
            n += ok
            if not ok:
                notes.append(f"⚠️ {_m}")
    for j in state.get("backup_jobs", []):
        if j.get("check"):
            ok, _m = each(f"check of {j.get('name')}", install_check, j.get("engine", "borg"), j, state)
            n += ok
            if not ok:
                notes.append(f"⚠️ {_m}")
    if root_ok:
        for j in state.get("backrest_jobs", []):
            ok, _m = each(f"plan {j.get('name')}", install_br_job, j, None)
            n += ok
            if not ok:
                notes.append(f"⚠️ {_m}")
        for j in state.get("replications", []):   # root's own copies of the SSH key and known_hosts
            ok, _m = each(f"replication {j.get('name')}", install_replication, j)
            n += ok
            if not ok:
                notes.append(f"⚠️ {_m}")
        for j in state.get("snapshot_jobs", []):  # (root scripts that delete snapshots: they were never rewritten)
            ok, _m = each(j.get("name"), generate_snapshot_job, j)
            n += ok
            if not ok:
                notes.append(f"⚠️ snapshot schedule {j.get('name')}: {_m}")
        dh = ROOT_LIB_DIR / f"{DISK_HEALTH_UNIT}.sh"
        # (on: its script is there — or, after a config restore on another computer, only its timer came back)
        if subprocess.run(["sudo", "-n", "test", "-f", str(dh)], capture_output=True).returncode == 0 or \
                Path(f"/etc/systemd/system/{DISK_HEALTH_UNIT}.timer").exists():
            install_outbox()
            ok, _m = _sudo_install_file(disk_health_script(state), dh, "0700")
            if ok:   # (its service too: an older one started the script directly — under SELinux it never ran)
                ok, _m = _sudo_install_file(disk_health_units(dh)[0],
                                            Path(f"/etc/systemd/system/{DISK_HEALTH_UNIT}.service"), "0644")
                subprocess.run(["sudo", "-n", "systemctl", "daemon-reload"], capture_output=True)
            n += ok
            if not ok:
                notes.append(f"⚠️ {_m}")
    else:
        skipped += (len(state.get("backrest_jobs", [])) + len(state.get("replications", []))
                    + len(state.get("snapshot_jobs", [])))
    if OS_ALERTS_SCRIPT.exists():
        ok, _m = each("OS error alerts", lambda: (bool(write_os_alerts_script(state)), ""))
        n += ok
        if not ok:
            notes.append(f"⚠️ {_m}")
    cc = checkin_cfg()
    if cc["kind"] != "off":      # (its helper was only ever written when you saved the check-ins: no fix reached it)
        ok, _m = each("check-ins", checkin_install, cc)
        n += ok
        if not ok:
            notes.append(f"⚠️ {_m}")
    notes.append(f"Rewrote {n} script(s).")
    if skipped:
        notes.append(f"{skipped} root-owned script(s) weren't changed (no sudo) — run 🩺 Setup Doctor › "
                     "🔄 Rewrite All Job Files again and enter your sudo password.")
    return notes


def has_job_files(state: dict) -> bool:
    """Anything whose files Rewrite All Job Files writes: backup jobs and syncs — and replications, snapshot
    schedules and PBS jobs, which aren't among all_jobs (a setup with only those still gets the newer files)."""
    return bool(all_jobs(state) or state.get("replications") or state.get("snapshot_jobs") or state.get("pbs_jobs"))


def state_has_root_jobs(state: dict) -> bool:
    """Does root run any of your jobs (so rewriting them, or their root copies, needs sudo)?"""
    return any(j.get("trigger") == "cron-root" for j in state.get("syncs", [])) or \
        bool(state.get("backrest_jobs") or state.get("replications") or state.get("snapshot_jobs"))


def rewrite_needs_root(state: dict) -> bool:
    """Does writing every file again need sudo? (The disk health check's own timer isn't a job: only when a power cut emptied it.)"""
    return state_has_root_jobs(state) or any(r["root"] for r in emptied_files(state))


def root_job_files(state: dict) -> list[str]:
    """Root's own copies of what its jobs need (made when a job is saved — missing after a restore on a new
    computer): replication keys + known hosts, root's rclone config and .sync marker records for root-scheduled
    syncs, Backrest plans' login files, and the 📮 outbox that carries their alerts. Needs sudo."""
    notes, bad = [], []
    roots = [j for j in state.get("syncs", []) if j.get("trigger") == "cron-root"]
    if roots:
        ok, err = install_root_rclone_config()
        if not ok:
            bad.append(err)
        copy_pins_for_root([p for j in roots for p in [j.get("source", ""), *sync_dests(j)] if p])
    for rep in state.get("replications", []):
        ok, err = install_rep_root_files(rep)
        if not ok:
            bad.append(f"replication {rep.get('name')}: {err}")
    for plan in state.get("backrest_jobs", []):
        ok, err = br_ensure_root_files(plan, refresh=True)
        if not ok:
            bad.append(f"Backrest plan {plan.get('plan_id') or plan.get('name')}: {err}")
    if state_has_root_jobs(state):
        ok, err = install_outbox(force=True)
        if not ok:
            bad.append(f"alert outbox: {err}")
        else:
            notes.append("Root's own copies of job keys / configs and the 📮 alert outbox are in place.")
    return notes + [f"⚠️ {b}" for b in bad]


def _try_files(what: str, fn, *args) -> tuple[bool, str]:
    """One job's extra files: a failure to write them is said, never the end of the whole rewrite."""
    try:
        r = fn(*args)
        # (a writer that refuses says "its files couldn't be written…" without the job: the note names it)
        return r[0], (r[1] if r[0] or not what or str(what) in str(r[1]) else f"{what}: {r[1]}")
    except Exception as e:  # noqa: BLE001
        return False, f"{what}: not rewritten ({getattr(e, 'strerror', None) or e})"


def format_change_notes(state: dict, was: int) -> list[str]:
    """What works differently for YOUR jobs once their files, written for settings format `was`, are written again. Plain notes: one
    that starts with a warning sign would count as a file that couldn't be written."""
    notes = []
    for j in state.get("syncs", []):
        if was < 44 and j.get("tool") != "rsync":
            pats = [re.split(r"(?:^|\s)#(?:\s|$)", str(x), maxsplit=1)[0].strip() for x in j.get("skip") or []]
            pats = [p for p in pats if re.search(r"[*?]", p) and not p.endswith("**")]
            if pats:
                notes.append(f"ℹ️ Sync '{sync_name(j)}': folders that match {', '.join(pats)} are now left out too, with everything in them, "
                             "as \"Skip these\" says (before, only files were). To go on copying them, change the line.")
        if was < 44 and j.get("trigger") == "cron-root" and not j.get("root_reads_user") and j.get("tool") != "rsync" and any(
                is_rclone_remote(x) for x in [j.get("source", ""), *(sync_dests(j) if j.get("mode") == "bisync" else [])]):
            reads = [x for x in root_read_foreign_folders(j) if " = " in x]
            if reads:
                notes.append(f"🔐 Sync '{sync_name(j)}' is run by root and reads a folder you control through a remote: {', '.join(reads)}. It "
                             "doesn't run until you agree: ✏️ Edit it and Save, then answer the question (or let it run as you).")
    stops = [sync_name(j) for j in state.get("syncs", []) if was < 44 and j.get("mode", "oneway") == "oneway"
             and j.get("max_delete_pct") is None and adv_value(j, "max_delete_pct", state)]
    if stops:
        notes.append(f"ℹ️ These mirrors now stop and ask you when they would delete more than {adv_value({}, 'max_delete_pct')}% of the files on the "
                     f"other side (20 files or more), in case files vanished by mistake: {', '.join(stops)}. Does one replace most of its files "
                     "all the time, like dated database dumps? Then change it for that one: ✏️ Edit › Advanced.")
    for j in state.get("backup_jobs", []) if was < 44 else []:
        pats = [x for x in excl_list(j.get("excludes", "")) if x.endswith("/") and not x.startswith("/")] if j.get("engine") == "tar" else []
        if pats:
            notes.append(f"ℹ️ tar job '{j.get('name')}': {', '.join(pats)} is now left out, as its excludes say (the / at the end made tar "
                         "back it up all the same). To go on backing it up, take it off the list.")
    return notes


def rewrite_all_job_files(state: dict, root_ok: bool) -> list[str]:
    """🩺 Setup Doctor › 🔄 Rewrite All Job Files: every script, unit, check, drill timer and limits file from the
    current settings — picks up fixes from a newer backupmanager and removes leftovers (merged plans' timers).
    Files edited by hand are kept as a copy (or put back, if you chose to keep yours)."""
    # a source folder that's a link: its scripts now refuse it (a backup of a link holds no files) — the folder it
    # points to instead, said in the notes (before the scripts are written, so they're written with it)
    take_in_settings(state)
    link_notes = []
    for j in state.get("restic_jobs", []) + state.get("backup_jobs", []):
        srcs = j.get("sources") or ([j["source"]] if j.get("source") else [])
        new, excl, ln = resolve_link_sources(srcs, j.get("excludes", ""), j.get("engine") or "restic")
        if ln:
            j["sources"], j["source"], j["excludes"] = new, new[0], excl
            link_notes += [f"🔗 {j.get('name')}: {x}" for x in ln]
    if link_notes:
        save_state(state)
    was = _int_or(state.get("settings_format"), 0)
    notes = link_notes + (format_change_notes(state, was) if was < SETTINGS_FORMAT else []) + regenerate_alert_scripts(state, root_ok)
    n = skipped = 0
    for kind, j in all_jobs(state):
        if kind not in ("restic", "borg", "kopia", "tar", "backrest"):
            continue
        root = kind == "backrest"
        if root and not root_ok:
            skipped += bool(j.get("drill") or j.get("limits"))
            continue
        if j.get("limits"):
            ok, _m = _try_files(f"limits of {j.get('name') or j.get('id')}", install_limits, kind, j)
            n += ok
            if not ok:
                notes.append(f"⚠️ {_m}")
        if j.get("drill"):
            ok, _m = _try_files(f"drill of {j.get('name') or j.get('id')}", install_drill_timer, kind, j)
            n += ok
            if not ok:
                notes.append(f"⚠️ {_m}")
        if j.get("pre_steps"):   # (a Backrest plan's are root's: only here with sudo — see above)
            ok, _m = _try_files(f"steps of {j.get('name') or j.get('id')}", install_pre_hook, kind, j)
            if not ok:
                notes.append(f"{'🔐' if ROOT_CMDS_REFUSED in _m else '⚠️'} {_m}")
    for j in state.get("syncs", []):
        root = j.get("trigger") == "cron-root"
        if root and not root_ok:
            continue
        if j.get("pre_steps") or root:
            ok, _m = _try_files(f"steps of {j.get('name') or j.get('id')}", install_pre_hook, "sync", j)   # a root-cron sync's steps move to a root-owned file
            if not ok:
                notes.append(f"{'🔐' if ROOT_CMDS_REFUSED in _m else '⚠️'} {_m}")
    if any(m.get("enabled", True) for m in state.get("monitors", [])):
        if "uptime" not in NS_LOADED and module_file("uptime")[0]:
            load_namespace_module("uptime")
        if "uptime" in NS_LOADED:
            install_watch_timer(state)
        else:   # (not stamped: asked again once the add-on is here)
            notes.append("⚠️ the uptime monitor's timer wasn't rewritten: its add-on isn't on this computer yet "
                         "(🧩 Plugins › Uptime monitor)")   # e.g. a longer time limit for a round of uptime checks
    # rclone mounts (your own, systemd --user): their units written again too (format 16: an encrypted config's
    # stored password, never a question; paths with % or $ kept as they are) — picked up at their next start
    nm = 0
    for m in state.get("mounts", []):
        if m.get("scope", "user") == "user" and m.get("remote") and m.get("mount_point"):
            # (only units the app made — named and written by it: a unit you made by hand, or named yourself, keeps
            # your own flags and stays the only one)
            if not mount_unit_ours(m):
                continue
            try:
                m.update(mount_with_own_flags(m))
                generate_mount_service(m)
                nm += 1
            except OSError as e:
                notes.append(f"⚠️ mount {m.get('name')}: {e.strerror or e}")
    if nm:
        run_systemctl_user("daemon-reload")
    if root_ok:
        notes += root_job_files(state)
    # (the two daily clean-ups' scripts: written only when they were switched on, so no fix reached them)
    for what, there, fn, arg in (("the clean-up of deleted jobs' copies", TRASH_TIMER, trash_install_timer, trash_keep_setting(state)),
                                 ("the clean-up of changed files' copies", FH_CLEAN_TIMER, fh_install_timer, state)):
        if (SCRIPTS_DIR / f"{there}.sh").exists():
            ok, _m = _try_files(what, fn, arg)
            n += ok
            if not ok:
                notes.append(f"⚠️ {what}: {_m}")
    notes += rewrite_emptied(state, root_ok)
    if n:
        notes.append(f"Rewrote {n} limits / restore-drill / clean-up file(s).")
    if skipped:
        notes.append(f"{skipped} Backrest plan(s) kept their drill / limits files (no sudo).")
    return notes


def webhook_problem(value: str) -> str | None:
    v = (value or "").strip()
    if not v:
        return None
    if not re.match(r"^https://(discord(app)?\.com|ptb\.discord\.com|canary\.discord\.com)/api/webhooks/\d+/\S+$", v):
        return "That doesn't look like a Discord webhook URL (https://discord.com/api/webhooks/…)."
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



