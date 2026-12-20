# =====================================================================================
# --- SNAPSHOTS, EXTRA BACKUP ENGINES (BORG / KOPIA / TAR), CLONEZILLA & DISCOVERY ---
# =====================================================================================
SCHEDULE_PRESETS: list[tuple[str, str]] = [
    ("Daily at 2:00 AM (*-*-* 02:00:00)", "*-*-* 02:00:00"),
    ("Hourly (hourly)", "hourly"),
    ("Every 6 Hours (*-*-* 00/6:00:00)", "*-*-* 00/6:00:00"),
    ("Weekly — Sunday 3:00 AM (Sun *-*-* 03:00:00)", "Sun *-*-* 03:00:00"),
    ("Manual Only (no systemd timer)", "manual"),
    ("Custom OnCalendar expression (edit below)", "CUSTOM"),
]


def sanitize_slug(name: str) -> str:
    return re.sub(r"[^A-Za-z0-9_.-]+", "-", (name or "").strip()).strip("-.")


def is_ssh_location(spec: str) -> bool:
    """'user@host:/path' — an rsync-over-SSH location (needs the user@ part and an absolute path)."""
    return bool(spec) and re.match(r"^[^/:@\s]+@[^/:\s]+:/", spec) is not None


def ssh_location_parts(spec: str) -> tuple[str, str]:
    host, _, path = spec.partition(":")
    return host, path


def is_rclone_remote(spec: str) -> bool:
    """True for 'remote:' / 'remote:path' (not local paths, not ssh:// or rclone:remote: specs, not
    user@host:/path rsync locations)."""
    if not spec or spec.startswith(("/", "~", ".")) or "://" in spec or spec.startswith("rclone:"):
        return False
    if is_ssh_location(spec):
        return False
    return re.match(r"^[^/:]+:", spec) is not None


def is_remote_location(spec: str) -> bool:
    return is_rclone_remote(spec) or is_ssh_location(spec)


def ssh_loc_run(spec: str, command: str, input_text: str | None = None, timeout: int = 30) -> tuple[int, str, str]:
    """Run a command on an rsync/SSH location's host (key-based, never prompts)."""
    host, _ = ssh_location_parts(spec)
    try:
        res = subprocess.run(["ssh", "-o", "BatchMode=yes", "-o", "ConnectTimeout=15", host, command],
                             input=input_text, capture_output=True, text=True, timeout=timeout)
        return res.returncode, res.stdout, res.stderr
    except subprocess.TimeoutExpired:
        return 124, "", "no answer"
    except OSError as e:
        return 127, "", str(e)


def put_in_place(items: list, new, same) -> None:
    """Replace the item `same` finds (any others it finds go), or add it at the end."""
    at = next((i for i, x in enumerate(items) if same(x)), None)
    items[:] = [x for i, x in enumerate(items) if i == at or not same(x)]
    if at is None:
        items.append(new)
    else:
        items[at] = new


def remote_path(path: str) -> str:
    """A folder on a remote as typed, only tidied. A leading / stays: on an SSH server nas:/srv/photos and nas:srv/photos are two
    folders (the second one is in your home folder there). It was dropped, and an edited sync went to the other one."""
    path = (path or "").strip()
    return ("/" if path.startswith("/") else "") + path.strip("/")


def remote_child(folder: str, name: str) -> str:
    folder = remote_path(folder)
    return f"{folder.rstrip('/')}/{name}" if folder else name


def join_location(base: str, rel: str) -> str:
    rel = rel.strip("/")
    if not rel:
        return base
    if base.endswith((":", "/")):
        return base + rel
    return f"{base}/{rel}"


def parent_location(loc: str) -> str:
    if is_rclone_remote(loc):
        remote, _, path = loc.partition(":")
        path = path.rstrip("/")
        return f"{remote}:{path.rpartition('/')[0]}" if "/" in path else f"{remote}:"
    return str(Path(loc).parent)


BACKUP_ENGINES: dict[str, dict] = {
    "borg": {
        "label": "Borg",
        "view": "view-borg",
        "dwm": True,
        "password": True,
        "repo_label": "Borg repository (local path, a path inside one of your rclone Mounts, or ssh://user@host:port/path):",
        "repo_placeholder": "/mnt/backup/borg-repo   or   ssh://user@nas:22/~/borg-repo",
        "list_label": "List Archives",
        "id_label": "Archive name to restore (first column):",
        "blurb": "Deduplicated, compressed, encrypted archives (Borg 1.x). Borg can't talk to rclone remotes "
                 "directly: use a mounted remote's path, or an SSH server that has borg installed.",
    },
    "kopia": {
        "label": "Kopia",
        "view": "view-kopia",
        "dwm": True,
        "password": True,
        "repo_label": "Kopia repository (local path, or rclone:remote:path via Kopia's rclone backend):",
        "repo_placeholder": "rclone:gdrive:kopia-repo   or   /mnt/backup/kopia",
        "list_label": "List Snapshots",
        "id_label": "Snapshot root object ID to restore (first column):",
        "blurb": "Deduplicated, encrypted snapshots with Kopia. Each job keeps its own connection config "
                 "under ~/.config/backupmanager/kopia/.",
    },
    "tar": {
        "label": "Tar",
        "view": "view-tar",
        "dwm": False,
        "password": False,
        "repo_label": "Archive destination folder (local path or rclone remote:path):",
        "repo_placeholder": "/mnt/backup/archives   or   gdrive:archives",
        "list_label": "List Archives",
        "id_label": "Archive file name to restore:",
        "blurb": "Plain .tar archives, optionally compressed and GPG-encrypted. Portable and simple, but every "
                 "run is a full copy, so keep the retention count modest.",
    },
}

TAR_COMPRESSION: dict[str, tuple[str, str, str | None]] = {
    # name: (extension, compress command, dependency id)
    "zstd": (".zst", "zstd -T0 -q -c", "zstd"),
    "gzip": (".gz", "gzip -c", "gzip"),
    "xz": (".xz", "xz -T0 -c", "xz"),
    "none": ("", "cat", None),
}


def backup_unit_base(engine: str, slug: str) -> str:
    return f"{engine}-backup-{slug}"


def backup_script_path(engine: str, slug: str) -> Path:
    return SCRIPTS_DIR / f"{backup_unit_base(engine, slug)}.sh"


def backup_logs_dir(engine: str) -> Path:
    return SCRIPTS_DIR / "logs" / f"{engine}-backup"


def get_unit_timer_status(unit_base: str, states: dict | None = None) -> dict:
    timer_name = f"{unit_base}.timer"
    service_name = f"{unit_base}.service"
    if states and timer_name in states and service_name in states:
        timer_active, svc_active = states[timer_name].get("ActiveState", ""), states[service_name].get("ActiveState", "")
        timer_enabled = states[timer_name].get("UnitFileState", "")
    else:
        _, timer_active = run_systemctl_user("is-active", timer_name)
        _, timer_enabled = run_systemctl_user("is-enabled", timer_name)
        _, svc_active = run_systemctl_user("is-active", service_name)
    return {
        "installed": (SYSTEMD_USER_DIR / timer_name).exists(),
        "timer_name": timer_name,
        "service_name": service_name,
        "timer_active": timer_active or "inactive",
        "timer_enabled": timer_enabled or "disabled",
        "svc_active": svc_active or "inactive",
    }


def timer_status_label(tstat: dict, schedule: str) -> str:
    if tstat["svc_active"] == "activating":
        return "⚡ running..."
    if (schedule or "manual").lower() == "manual" or not tstat["installed"]:
        return "○ Manual only"
    if tstat["timer_active"] == "active":
        return f"● {tstat['timer_active']} ({tstat['timer_enabled']})"
    return f"○ {tstat['timer_active']}"


def _write_user_backup_units(
    unit_base: str, description: str, script_path: Path, schedule: str, timer_wanted: bool
) -> tuple[bool, str]:
    SYSTEMD_USER_DIR.mkdir(parents=True, exist_ok=True)
    service_path = SYSTEMD_USER_DIR / f"{unit_base}.service"
    timer_path = SYSTEMD_USER_DIR / f"{unit_base}.timer"
    fh_keep_many([service_path, timer_path], f"before saving {unit_base}")
    put_file(service_path, f"""[Unit]
Description={description}
After=network-online.target
Wants=network-online.target

[Service]
Type=oneshot
ExecStart={script_path}
StandardOutput=journal
StandardError=journal
""", None)
    if schedule and schedule.lower() != "manual" and timer_wanted:
        put_file(timer_path, f"""[Unit]
Description=Schedule for {description}

[Timer]
OnCalendar={oncal_days_out(schedule)}
Persistent=true
RandomizedDelaySec=2m

[Install]
WantedBy=timers.target
""", None)
        run_systemctl_user("daemon-reload")
        ok, out = run_systemctl_user("enable", "--now", timer_path.name)
        if not ok:
            return False, f"Saved {script_path.name}, but timer enable failed: {out}"
        return True, f"Saved {script_path.name} & enabled timer ({schedule})" + linger_note()
    run_systemctl_user("disable", "--now", timer_path.name)
    if timer_path.exists():
        timer_path.unlink()
    run_systemctl_user("daemon-reload")
    why = "timer paused" if (schedule or "manual").lower() != "manual" else "manual schedule"
    return True, f"Saved {script_path.name} ({why} — timer disabled)"


def remove_backup_job_files(engine: str, slug: str, job: dict | None = None) -> None:
    base = backup_unit_base(engine, slug)
    side, side_units = job_side_paths(engine, job or {"name": slug, "engine": engine})
    if job is not None:
        trash_save(engine, job, [SYSTEMD_USER_DIR / f"{base}.timer", SYSTEMD_USER_DIR / f"{base}.service",
                                 backup_script_path(engine, slug), *backup_helper_paths(engine, slug), *side],
                   [(f"{base}.timer", "user"), *side_units])
    remove_job_side_files(engine, job or {"name": slug, "engine": engine}, side)
    skipped_reports_remove(base)   # (its 📄 skipped-files reports)
    run_systemctl_user("disable", "--now", f"{base}.timer")
    run_systemctl_user("stop", f"{base}.service")
    for p in (
        SYSTEMD_USER_DIR / f"{base}.timer",
        SYSTEMD_USER_DIR / f"{base}.service",
        backup_script_path(engine, slug),
        *backup_helper_paths(engine, slug),     # (its lists: Borg's)
    ):
        if p.exists():
            p.unlink()
    run_systemctl_user("daemon-reload")


def job_sources(job: dict) -> list[str]:
    """All folders a backup job saves (older jobs only have 'source')."""
    srcs = [x for x in (job.get("sources") or []) if x]
    return srcs or ([job["source"]] if job.get("source") else [])


def sources_display(job: dict) -> str:
    srcs = job_sources(job)
    return srcs[0] + (f"  (+{len(srcs) - 1} more)" if len(srcs) > 1 else "") if srcs else "-"


def parse_source_lines(text: str) -> list[str]:
    """One folder per line → clean absolute paths, duplicates dropped (order kept)."""
    out: list[str] = []
    for line in (text or "").splitlines():
        p = line.strip().strip('"').strip("'")
        if not p:
            continue
        p = os.path.expanduser(p)
        p = p.rstrip("/") or "/"
        if p not in out:
            out.append(p)
    return out


CLONEZILLA_CACHE = "/var/cache/backupmanager-clonezilla"
# After Clonezilla wrote to a cloud remote: rclone uploads in the background, and unmounting ends it — the image never arrived,
# and "✅" was said. Its cache marks every file not uploaded yet ("Dirty"): wait until none is left.
CLONEZILLA_UPLOAD_BASH = r"""
# (this remote's only. "?": sudo can't look without its password any more — after hours of uploading it had expired, and a refused
# sudo counted as "0 left": "Everything is uploaded" while it wasn't. Asked once, for someone who's there; never a guess)
bm_left() { sudo -n true 2>/dev/null || { echo '?'; return; }; sudo -n grep -rlsE '"Dirty": *true' "$CACHE/vfsMeta/${RNAME:-}" 2>/dev/null | wc -l; }
bm_count() { N=$(bm_left); if [ "$N" = '?' ] && sudo -v; then N=$(bm_left); fi; }
STOP=''; OFF=''; trap 'STOP=1' INT
bm_count
[ "$N" != 0 ] && [ "$N" != '?' ] && echo && echo ">>> Uploading the image: this can take hours. (Ctrl+C: stop waiting, and leave it uploading.)"
while [ "$N" != 0 ] && [ "$N" != '?' ] && [ -z "$STOP" ]; do
    findmnt -rn /home/partimag >/dev/null || { echo "!!! The upload stopped: the remote isn't mounted any more."; OFF=1; break; }
    printf '\r    %s file(s) left…   ' "$N"; sleep 5; bm_count
done
trap - INT
if [ "$N" != 0 ]; then
    if [ "$N" = '?' ]; then echo; echo "!!! It can't be told whether the image is uploaded: sudo wasn't allowed to look (its password ran out meanwhile)."
        echo "    Nothing was unmounted, so an upload goes on. Look yourself: sudo grep -rl '\"Dirty\": *true' $CACHE/vfsMeta | wc -l  (0: done)"
    else echo; echo "!!! $N file(s) are NOT uploaded yet. They are safe in $CACHE."; fi
    if [ -n "$OFF" ]; then echo "    Start Clonezilla here again with the same remote: the upload goes on from there."
    else echo "    /home/partimag stays mounted, so the upload goes on. When it's done: sudo umount /home/partimag"; fi
    trap - EXIT     # (the running mount still needs its settings)
    exit 75
fi
echo; echo ">>> Everything is uploaded."
# (a login refreshed meanwhile: back into your own settings, unless those changed too)
if ! sudo cmp -s "$RC_DIR/before" "$RC_DIR/rclone.conf" && sudo cmp -s "$RC_DIR/before" "$CONF"; then
    REALCONF=$(readlink -f -- "$CONF")      # (beside it, then swapped: emptied first, a full disk took every login)
    ( umask 077; sudo cat "$RC_DIR/rclone.conf" > "$REALCONF.bm-new" ) && cmp -s <(sudo cat "$RC_DIR/rclone.conf") "$REALCONF.bm-new" && \
        mv -f -- "$REALCONF.bm-new" "$REALCONF" || rm -f -- "$REALCONF.bm-new"
fi
"""


def resolve_link_sources(sources: list[str], excludes: str, kind: str = "restic") -> tuple[list[str], str, list[str]]:
    """A source folder given as a link (Documents -> /data/docs): backup tools save a link as a link — the backup
    would hold no files. Saved as the folder it points to instead, and an exclude written under the link's path
    follows it. Returns (sources, excludes, notes said to you)."""
    out, notes, moved = [], [], []
    for s in sources:
        p = os.path.expanduser(s).rstrip("/") or "/"
        if os.path.islink(p) and os.path.isdir(p):
            real = os.path.realpath(p)
            out.append(real)
            moved.append((p, real))
            notes.append(f"{p} is a link — the job backs up the folder it points to: {real}")
        else:
            out.append(s)
    parts = excl_list(excludes)
    for i, ex in enumerate(parts):
        for old, new in moved:
            if ex == old or ex.startswith(old + "/"):
                # (tar's and Kopia's scripts look for the job's folder at the start, as it is)
                # (Borg: a folder below it follows the link's own name, whose end is then no line's end — written as a
                # usual pattern; only the link's folder itself may need the exact form)
                head = borg_fm_literal(new) if kind == "borg" and ex != old else \
                    path_as_exclude(kind, new) if kind in ("restic", "borg") else new
                parts[i] = head + ex[len(old):]
    return out, (excl_text(parts) if moved else excludes), notes


def dest_path_problem(repo: str) -> str | None:
    """A destination on this computer must be a full path: "backups" means another folder for the timer than for the app —
    two repositories, each with half of the backups."""
    r = (repo or "").strip()
    r = r[6:] if r.startswith("local:") else r
    if not r or (":" in r and not r.startswith((".", "/", "~", "$"))):
        return None      # (a remote: sftp:…, rclone:…, user@host:…, b2:…)
    if os.path.isabs(os.path.expanduser(r)):
        return None
    return f"'{repo}' isn't a full path — use one starting with / (or ~), or a remote like name:folder."


def kopia_address_problem(repo: str) -> str | None:
    """Kopia takes a folder or an rclone remote: user@nas:/folder, ssh://… and restic's sftp:user@nas:… were saved as
    folders, and every run failed."""
    r = (repo or "").strip()
    if not r or os.path.isabs(os.path.expanduser(r)):
        return None
    if not re.match(r"(rclone:)?sftp:(//|[^/]*@)", r) and (is_rclone_remote(r) or (
            r.startswith("rclone:") and is_rclone_remote(r[len("rclone:"):]))):
        return None
    return (f"Kopia can't use '{repo}'. Give a full path, or an rclone remote like name:folder. For another computer over SSH: "
            "add it as an SFTP remote in rclone first, then use that remote's name.")


def sources_problem(paths: list[str]) -> str | None:
    if not paths:
        return "Add at least one folder to back up."
    for p in paths:
        if not os.path.isabs(p):
            return f"'{p}' isn't a full path — use one starting with / (or ~)."
        if is_rclone_remote(p):
            return f"'{p}' is a remote; back-up sources must be local folders (mount the remote first)."
        if os.path.isfile(os.path.expanduser(p)):    # (the scripts take folders: a file made every run fail)
            return f"'{p}' is a file — backups take folders: add the folder it's in."
    for a in paths:
        for b in paths:
            if a != b and (b.rstrip("/") + "/").startswith(a.rstrip("/") + "/"):
                return f"{b} is inside {a}, so it would be saved twice — remove one of them."
    return None


def _bash_array(paths: list[str]) -> str:
    return " ".join(f'"{_bash_dq(p)}"' for p in paths)


def _backup_script_preamble(engine_label: str, slug: str, unit_base: str, discord_webhook: str, log_dir: Path,
                            lists: tuple[str, str], extras: bool = True, gate_key: str = "", repeat: str = "hourly") -> str:
    """lists: (bash that reads the job's helper files, bash that stops a run when one couldn't be read): engine_lists_bash."""
    bm_tag_src = bm_tag_bash(f"{engine_label} backup", slug)
    read_lists, check_lists = lists
    return f"""#!/usr/bin/env bash
set -o pipefail
export BORG_EXIT_CODES=legacy   # (Borg: 1 = warning, 2 = error — "modern" codes set elsewhere would read as failures)
{rclone_pass_bash()}

# --- {engine_label.upper()} BACKUP JOB: {slug} (Auto-generated by backupmanager) ---
# Modes: (none)=backup+prune | --list | --restore ID TARGET_DIR | --prune-only | --check (only looks whether it can run)
{read_lists}
LOG_DIR="{log_dir}"
LOCK_FILE="$LOG_DIR/.{unit_base}.lock"   # in your folder: one in /tmp could be made by anyone to block backups
DISCORD_WEBHOOK={discord_webhook}

mkdir -p "$LOG_DIR"
RUN_LOG="$LOG_DIR/{slug}-$(date +%Y-%m-%d_%H-%M-%S).log"
RUN_SEG=$(( $( {{ wc -l < "$RUN_LOG"; }} 2>/dev/null || echo 0) + 1 ))   # (this run's first line: two runs in one second share a log)

log_line() {{
    echo "$(date): $1" | tee -a "$RUN_LOG"
}}
{WATCHDOG_BASH}
{FLUSH_BASH}
{NET_MOUNTS_BASH}
{WHY_BASH}
SKIP_DIR={shlex.quote(str(SKIPPED_DIR))}; SKIP_KEY={shlex.quote(unit_base)}   # 📄 what a run didn't back up, and why
SKIP_WHAT="{_bash_dq(engine_label)} job '{_bash_dq(slug)}': $SOURCE_DIR"
{SKIP_REPORT_BASH}
# an address that opened once and now has no repository is a disk that isn't mounted (there, or on the server), never a
# reason to make a new one: that "backup" landed on the wrong disk and said it went fine
opened_note() {{ echo "$LOG_DIR/.{slug}.opened.$(printf '%s' "$TARGET_NAME" | md5sum | cut -c1-12)"; }}
opened_before() {{
    [[ -e "$(opened_note)" ]] || return 1
    log_line "ERROR: the repository at $TARGET_NAME is gone: it was there at an earlier run. Not making a new one - not backed up. Is its disk mounted (on the server too)? If you removed it on purpose: rm '$(opened_note)'"
    notify_discord "🛑 {engine_label} repository gone" 15158332 "$TARGET_NAME opened at an earlier run and now holds no repository - nothing was backed up there, and no new one was made. Is its disk mounted (on the server too)? If you removed it on purpose: rm '$(opened_note)'"
    return 0
}}
BM_MODE="${{1:-}}"     # (--list, --restore, --test, --prune-only: not a backup run)
net_mount_note() {{   # net_mount_note → the network / cloud mounts left out, said in the log
    local M
    while IFS= LC_ALL=C read -r M; do
        [[ -n "$M" ]] || continue
        # (only in a backup: listing or testing archives made a log of its own with it, which counted as the job's newest run)
        [[ "${{BM_MODE:-}}" == --* ]] || log_line "Left out (a network / cloud mount, not this computer's files): $M" >&2
        printf '%s\\n' "$M"
    done < <(bm_net_mounts "${{SOURCE_DIRS[@]}}")
}}

json_escape() {{
    if command -v python3 >/dev/null 2>&1; then
        printf '%s' "$1" | tail -c 6000 | python3 -I -c 'import json,sys; print(json.dumps(sys.stdin.buffer.read().decode("utf-8","replace"))[1:-1])'
    else
        printf '%s' "$1" | tail -c 6000 | sed 's/\\\\/\\\\\\\\/g; s/"/\\\\"/g' | awk '{{printf "%s\\\\n", $0}}' | sed 's/\\\\n$//'
    fi
}}

{bm_tag_src}
{alert_gate_bash(gate_key or unit_base, repeat)}
notify_discord() {{
    local TITLE="$1" COLOR="$2" DETAIL="$3"
    bm_gate "$TITLE" "$COLOR" || return 0     # (repeats: the job's "when it keeps failing" setting)
    TITLE="$BM_GATE_TITLE"
    {notify_hook_line(extras)}
    [[ -z "$DISCORD_WEBHOOK" ]] && {{ bm_gate_sent none; return; }}
    {discord_levels_bash("$COLOR")}
    local SAFE_DETAIL=$(json_escape "$DETAIL")
    local SAFE_SRC=$(json_escape "$SOURCE_DIR")
    local SAFE_TGT=$(json_escape "$TARGET_DISPLAY")
    local HOST=$(uname -n)
    local PAYLOAD
    PAYLOAD=$(cat <<EOF
{{
  "username": "{engine_label} Backup Bot",
  "embeds": [{{
    "title": "$TITLE on $HOST",
    "color": $COLOR,
    "fields": [
      {{ "name": "Job", "value": "\\`{slug}\\`", "inline": true }},
      {{ "name": "Source", "value": "\\`$SAFE_SRC\\`", "inline": false }},
      {{ "name": "Target", "value": "\\`$SAFE_TGT\\`", "inline": false }},
      {{ "name": "Details", "value": "\\`\\`\\`$SAFE_DETAIL\\`\\`\\`", "inline": false }}
    ],
    "timestamp": "$(date -u +%Y-%m-%dT%H:%M:%SZ)"
  }}]
}}
EOF
)
    bm_discord_post "$PAYLOAD"   # (the address: not on curl's command line; a report attached when there is one)
    bm_gate_sent $(( $? != 0 ))
}}
bm_watchdog log_line   # ⏱ a step where nothing moves for 30 minutes is stopped (never a long backup that's moving). Started here: it knows only the functions defined above, and it has to be able to tell you
{check_lists}
if ! exec 200>"$LOCK_FILE"; then
    log_line "ERROR: couldn't open the lock file $LOCK_FILE - not backing up."
    notify_discord "⚠️ Backup Didn't Run" 15158332 "Couldn't open its lock file $LOCK_FILE."
    exit 1
fi
# (listing, testing or restoring backups never takes the backup's lock — a long restore no longer makes the
# scheduled backups skip, and a check isn't turned away by a backup that's running; the tool's own locks protect it)
# (borg: a restore holds the repository's own lock — a backup then waits 10 minutes and fails: borg keeps this
# lock for those, so a backup during a long restore is skipped quietly as before)
NOLOCK=0; [[ "${{1:-}}" == --test{"" if engine_label.lower().startswith("borg") else ' || "${1:-}" == --list || "${1:-}" == --restore'} ]] && NOLOCK=1
if [[ $NOLOCK == 0 ]] && ! flock -n 200; then
    log_line "SKIPPED: Another run of '{slug}' is already in progress."
    # (once is normal — a run that's still going; several in a row means one is stuck, and nothing is backed up)
    SK=$(( $(cat "$LOG_DIR/.{slug}.skips" 2>/dev/null || echo 0) + 1 ))
    echo "$SK" > "$LOG_DIR/.{slug}.skips"
    (( SK == 3 )) && notify_discord "⚠️ Backup Skipped 3 Times in a Row" 15105570 "Each run found an earlier one still going - it may be stuck. Look at Active / Running jobs (or stop it there)."
    [[ -n "${{BM_MANUAL:-}}" || -z "${{INVOCATION_ID:-}}" ]] && exit 4   # (started by you: say it didn't run)
    exit 0
fi
[[ $NOLOCK == 1 ]] || rm -f "$LOG_DIR/.{slug}.skips"
# a timer run just after start-up (a missed run caught up): a schedule that runs as you can't wait for the network,
# so this waits a little for it (2 minutes at most; a computer without a network just carries on)
if [[ -z "${{BM_MANUAL:-}}" && -n "${{INVOCATION_ID:-}}" ]] && command -v ip >/dev/null 2>&1 && \
        (( $(cut -d. -f1 /proc/uptime 2>/dev/null || echo 9999) < 900 )); then
    for _w in $(seq 1 40); do
        {{ ip route show default; ip -6 route show default; }} 2>/dev/null | grep -q . && break; sleep 3
    done
fi

{LOG_TIDY_BASH}
bm_log_tidy "$LOG_DIR" "{slug}-{LOG_DATE_GLOB}.log"   # (its logs: 60 days, and the newest 200 at most)
bm_log_tidy "$LOG_DIR" "check-{unit_base}-{LOG_DATE_GLOB}.log" 400   # (its checks and restore drills too)
bm_log_tidy "$LOG_DIR" "drill-{unit_base}-{LOG_DATE_GLOB}.log" 400

{marker_check_bash()}
{SOURCES_BASH}
restore_args_or_die() {{
    if [[ -z "$1" || -z "$2" ]]; then
        echo "usage: $0 --restore ID TARGET_DIR"
        exit 2
    fi
    mkdir -p "$2" || exit 1
}}
"""


def _engine_driver(label: str, kind_word: str) -> str:
    """Shared run logic for Borg / Kopia / Tar: every destination in turn, like Restic.

    Each engine body defines use_repo N, repo_ready [create], backup_current, prune_current,
    list_current and restore_current ID DIR, and sets TARGET_NAME in use_repo.
    """
    return f"""
IDX=$(( ${{REPO_INDEX:-1}} - 1 ))
if (( IDX < 0 || IDX >= N_REPOS )); then
    echo "REPO_INDEX must be between 1 and $N_REPOS"
    exit 2
fi

case "$1" in
    --list)
        use_repo "$IDX"
        repo_ready || exit 1
        list_current
        exit $?
        ;;
    --restore)
        restore_args_or_die "$2" "$3"
        use_repo "$IDX"
        repo_ready || exit 1
        restore_current "$2" "$3" || exit
        bm_flush "$3" || {{ echo "ERROR: the files were put back, but $BM_FLUSH_WHY. They may not survive a power cut: check that disk, then restore again."; exit 1; }}
        exit 0
        ;;
    --test)   # (reads an archive whole — fetched, decrypted, unpacked to nowhere: every byte checked, nothing written)
        use_repo "$IDX"
        repo_ready || exit 1
        declare -F test_current >/dev/null || {{ echo "--test: not for this kind of backup"; exit 2; }}
        test_current "$2"
        exit $?
        ;;
    --prune-only)
        [[ "{label}" != Kopia ]] && bm_prune_refused "$JOB_SLUG" && exit 1
        RC_ALL=0
        for (( i = 0; i < N_REPOS; i++ )); do
            use_repo "$i"
            repo_ready || {{ RC_ALL=1; continue; }}
            [[ -n "${{BORG_REPO:-}}" ]] && {{
{borg_unlock_bash('"' + _bash_dq(str(HOOKS_DIR)) + '/borg-backup-$JOB_SLUG.unlock"', "borg", "            ", raw=True)}
            }}
            if [[ "{label}" != Kopia ]]; then      # (Kopia's own rule keeps every one until a run compared)
                bm_since_refused "$TARGET_NAME" && {{ RC_ALL=1; continue; }}
                if [[ "{label}" != Tar && -n "$(bm_kept_ids "$TARGET_NAME")" ]]; then
                    log_line "NOT thinned: files went missing while a folder was away or empty, and the backups in $TARGET_NAME from before are kept for 30 days. All as it should be? Enter on the job › 🔓 Release, then again."
                    RC_ALL=1
                    continue
                fi
            fi
            OTHERS=$(others_here)
            if [[ -n "$OTHERS" ]]; then
                log_line "NOT pruned: another computer ($OTHERS) also keeps archives named $PREFIX-… on $TARGET_NAME - $(others_fix)"
                RC_ALL=1
                continue
            fi
            # (as the nightly run asks: by date, the good ones would go and the wrong one stay)
            ODD=$(clock_odd)
            if [[ -n "$ODD" ]]; then
                log_line "NOT thinned: ${{ODD%% *}} on $TARGET_NAME is dated ${{ODD#* }}, later than now ($(date '+%Y-%m-%d %H:%M')) - check this computer's clock; if it's right, delete just that one first"
                RC_ALL=1
                continue
            fi
            log_line "Running manual prune for '$JOB_SLUG' on $TARGET_NAME..."
            prune_current || RC_ALL=1
        done
        exit $RC_ALL
        ;;
esac

{pre_hook_bash(str(HOOKS_DIR) + '/$(basename "$0" .sh).pre.sh')}
# (after the steps: one may wake or mount what holds a folder, or fill it with a dump)
bm_sources {label} "$JOB_SLUG"

OK_REPOS=()
FAILED_REPOS=()
NOTES=""
for (( i = 0; i < N_REPOS; i++ )); do
    use_repo "$i"
    if (( ${{#SOURCE_DIRS[@]}} == 0 )); then      # (they went away during an earlier destination's backup)
        FAILED_REPOS+=("$TARGET_NAME - none of the folders is there any more")
        continue
    fi
    if ! crumb_guard destination "${{CRUMB_DST_PATHS[$i]:-}}" "${{CRUMB_DST_IDS[$i]:-}}"; then
        log_line "SKIPPED $TARGET_NAME: $CRUMB_INFO"
        notify_discord "🛑 {label} Backup: wrong or missing drive" 15105570 "$TARGET_NAME: $CRUMB_INFO"
        FAILED_REPOS+=("$TARGET_NAME (wrong or missing drive)")
        continue
    fi
    SEG=$(( $(wc -l 2>/dev/null < "$RUN_LOG" || echo 0) + 1 ))   # where this destination's output starts
    if ! repo_ready create; then
        FAILED_REPOS+=("$TARGET_NAME - can't open it: $(bm_why "$RUN_LOG" "$SEG")")
        continue
    fi
    log_line "Starting {label} backup ($((i + 1))/$N_REPOS): $SOURCE_DIR -> $TARGET_NAME"
    BACKUP_NOTE=""
    bm_dest_note "$TARGET_NAME" "${{CRUMB_DST_PATHS[$i]:-}}" "${{CRUMB_DST_IDS[$i]:-}}"
    # (since when a folder is away, or all are empty: once it's back, the backup from before is compared — see bm_back_engine. Noted before
    # this backup is made without it: a run cut off after that counts too. Kopia keeps a history of its own for each folder: one that's
    # skipped loses nothing)
    bm_since_skips "$TARGET_NAME"{" all-only" if label == "Kopia" else ""}
    backup_current
    RC=$?
    if (( RC != 0 )); then
        WHY=$(bm_why "$RUN_LOG" "$SEG")
        log_line "ERROR: {label} backup to $TARGET_NAME failed (exit code $RC): $WHY"
        notify_discord "⚠️ {label} Backup Failed" 15158332 "$TARGET_NAME: $WHY"$'\n\n'"$(tail -n 8 "$RUN_LOG")"
        FAILED_REPOS+=("$TARGET_NAME - $WHY")
        continue
    fi
    if ! bm_dest_there; then
        log_line "ERROR: the backup to $TARGET_NAME doesn't count: $BM_GONE"
        notify_discord "⚠️ {label} Backup Failed" 15158332 "$TARGET_NAME: $BM_GONE"
        FAILED_REPOS+=("$TARGET_NAME - $BM_GONE")
        continue
    fi
    if ! bm_sources_again {label} "$TARGET_NAME"; then
        log_line "ERROR: the backup to $TARGET_NAME doesn't count: its folders went away while they were read. Nothing old is removed."
        FAILED_REPOS+=("$TARGET_NAME - the folders went away while they were read")
        continue
    fi
    UNREAD=$(bm_unreadable "$RUN_LOG" "$SEG")
    [[ -n "$UNREAD" ]] && log_line "WARNING: backup to $TARGET_NAME made, but $UNREAD" && \
        NOTES+=$'\n'"⚠️ $TARGET_NAME: $UNREAD"
    # (the expected size — Borg says how many files it read; once per run, from the first destination)
    NF=$(tail -n +"$SEG" "$RUN_LOG" | grep -oE 'Number of files: [0-9]+' | tail -n 1 | grep -oE '[0-9]+')
    (( ${{#SRC_SKIPPED[@]}} )) && NF=""     # (fewer on purpose: said already)
{size_band_bash("$LOG_DIR/.$JOB_SLUG.files", 50, "$SOURCE_DIR")}
    [[ -n "$BACKUP_NOTE" ]] && NOTES+=$'\\n'"$TARGET_NAME: $BACKUP_NOTE"
    AWAY_HOLD=0; bm_away_hold "$TARGET_NAME"{" all-only" if label == "Kopia" else ""} && AWAY_HOLD=1
    (( SRC_EMPTY && ! AWAY_HOLD )) && NOTES+=$'\n'"⚠️ $TARGET_NAME: the folders being backed up are EMPTY (only their .sync marker left). Old {kind_word} are cleaned up all the same (this job's own choice, in ⚙️ Advanced): get files back while there are any: ♻️ Get a File Back."
    if (( AWAY_HOLD && ${{#SRC_SKIPPED[@]}} )) && [[ "{label}" != Kopia ]]; then
        log_line "Retention held: ${{#SRC_SKIPPED[@]}} folder(s) skipped - the old {kind_word} hold their last good copies."
    elif (( AWAY_HOLD )); then
        log_line "WARNING: the source has no files left (only its .sync marker) - old {kind_word} on $TARGET_NAME were kept, not thinned"
        NOTES+=$'\n'"⚠️ $TARGET_NAME: the folders being backed up are EMPTY (only their .sync marker left) - deleted by mistake? Old {kind_word} were kept (none thinned) so a good copy stays. Get files back: ♻️ Get a File Back."
    elif bm_back_engine "$TARGET_NAME" {label.lower()}; then :      # (said there)
    elif ODD=$(clock_odd) && [[ -n "$ODD" ]]; then
        log_line "WARNING: ${{ODD%% *}} on $TARGET_NAME is dated ${{ODD#* }}, later than now - old {kind_word} were kept, not thinned"
        NOTES+=$'\n'"🕰 $TARGET_NAME: a backup there (${{ODD%% *}}) is dated ${{ODD#* }}, and this computer says it's $(date '+%Y-%m-%d %H:%M'). Cleaning up by date would now delete the wrong ones, so nothing is removed. Is this computer's clock right? If it is, the clock was wrong when that one was made: delete just that one, or leave it - cleaning up starts again once that date has passed."
    elif OTHERS=$(others_here) && [[ -n "$OTHERS" ]]; then
        # (another computer keeps {kind_word} under the same names here — two computers with a job called "home"
        # on one NAS: each one's retention deleted the other's)
        log_line "WARNING: another computer ($OTHERS) also keeps {kind_word} named $PREFIX-… on $TARGET_NAME - old ones weren't removed, so neither deletes the other's."
        # (its own warning — not inside the green "completed" one, which those who chose warnings only never see:
        # retention stopped, the destination keeps growing)
        notify_discord "⚠️ {label}: old {kind_word} not removed on $TARGET_NAME" 15105570 "Another computer ($OTHERS) also keeps {kind_word} named $PREFIX-… here, so none were removed (its retention and this one's would delete each other's). The backup itself ran. Give one of the jobs another name - or, if $OTHERS is this computer (renamed or reinstalled): $(others_fix)"
    elif ! prune_current; then
        log_line "WARNING: pruning old {kind_word} on $TARGET_NAME failed (the backup itself succeeded)."
        NOTES+=$'\n'"⚠️ $TARGET_NAME: old {kind_word} weren't removed (retention failed) - it keeps growing until that's fixed"
    fi
    [[ -n "${{CRUMB_DST_IDS[$i]:-}}" && -d "${{CRUMB_DST_PATHS[$i]}}" && ! -s "${{CRUMB_DST_PATHS[$i]}}/$CRUMB_NAME" ]] \
        && bm_dest_there && crumb_write destination "${{CRUMB_DST_PATHS[$i]}}" "${{CRUMB_DST_IDS[$i]}}"
    # ("backed up" means arrived: a destination folder that's a cloud mount uploads after the backup said done)
    UP_AT="${{CRUMB_DST_PATHS[$i]:-}}"; [[ -n "$UP_AT" ]] || UP_AT="${{REPOS[$i]:-}}"     # (Kopia keeps no breadcrumb: its address)
    if [[ "$UP_AT" == /* ]] && [[ "$(findmnt -n -o FSTYPE --target "$UP_AT" 2>/dev/null | tail -n 1)" == fuse.rclone ]]; then
        BM_UPLOADING=""; bm_rclone_settle "$UP_AT"
        [[ -n "$BM_UPLOADING" ]] && log_line "WARNING: $BM_UPLOADING" && NOTES+=$'\n'"⚠️ ⏳ $TARGET_NAME: $BM_UPLOADING"
    fi
    OK_REPOS+=("$TARGET_NAME")
done
# (a password changed on purpose: once every destination took it, the flag goes — a later change without it is
# noticed again)
(( ${{#FAILED_REPOS[@]}} == 0 )) && rm -f "${{PASS_FILE:-/nonexistent}}.changed" 2>/dev/null

[[ -n "${{BM_PRESTEP_WARN:-}}" ]] && NOTES+=$'\n'"⚠️ $BM_PRESTEP_WARN"   # (its own ⚠️ went out too; the end isn't ✅)
# what wasn't backed up, and why: a report, attached to the alert (a run that skipped nothing: this job's reports go)
if (( ${{#OK_REPOS[@]}} > 0 )); then
    if bm_skip_report "$SKIP_DIR" "$SKIP_KEY" "$SKIP_WHAT" "$RUN_LOG" "$RUN_SEG"; then
        log_line "WARNING: $BM_SKIP_N item(s) were not backed up - the list, and why: $BM_SKIP_FILE"
        NOTES+=$'\n'"📄 $BM_SKIP_N item(s) not backed up - the full list and why is attached (also in $BM_SKIP_FILE)"
        export BM_ATTACH="$BM_SKIP_FILE"
    else
        bm_skip_clear "$SKIP_DIR" "$SKIP_KEY"
    fi
fi
SUMMARY="Backed up to ${{#OK_REPOS[@]}} of $N_REPOS destination(s)."
for R in "${{OK_REPOS[@]}}"; do SUMMARY+=$'\\n'"✓ $R"; done
for R in "${{FAILED_REPOS[@]}}"; do SUMMARY+=$'\\n'"✗ $R"; done
SUMMARY+="$NOTES"
NEXT=$(bm_next "$SUMMARY"); [[ -n "$NEXT" ]] && SUMMARY+=$'\\n\\n'"$NEXT"
if (( ${{#FAILED_REPOS[@]}} > 0 )); then
    log_line "{label} backup '$JOB_SLUG' finished with errors: $SUMMARY"
    notify_discord "⚠️ {label} Backup Partly Failed" 15158332 "$SUMMARY"
    exit 1
fi
if [[ -n "${{SIZE_WARN:-}}" ]]; then   # (a completed backup — said with a warning)
    log_line "WARNING: $SIZE_WARN"
    log_line "Completed {label} backup '$JOB_SLUG' with warnings: $SUMMARY"
    BM_GATE_DONE=1 notify_discord "⚠️ {label} Backup: Unusual Size" 15105570 "$SIZE_WARN"$'\n\n'"$SUMMARY"
    exit 0
fi
if [[ -n "$NOTES" ]] && grep -qE '⚠️|🕰|📄|warning|changed while|couldn.t be read' <<<"$NOTES"; then
    # (made, but not all of it: its own ⚠️ — never inside a ✅ that may be switched off)
    log_line "Completed {label} backup '$JOB_SLUG' with warnings: $SUMMARY"
    BM_GATE_DONE=1 notify_discord "⚠️ {label} Backup Completed with Warnings" 15105570 "$SUMMARY"
    exit 0
fi
if (( ${{#SRC_SKIPPED[@]}} )); then     # (said when it began, and weekly — here it's a run that did what it could)
    SUMMARY+=$'\\n'"📂 skipped for now: $(printf '%s, ' "${{SRC_SKIPPED[@]}}" | sed 's/, $//')"
    log_line "Completed {label} backup '$JOB_SLUG' with warnings: $SUMMARY"
    notify_discord "✅ {label} Backup Completed (${{#SRC_SKIPPED[@]}} folder(s) skipped)" 3066993 "$SUMMARY"
    exit 0
fi
log_line "Completed {label} backup '$JOB_SLUG': $SUMMARY"
notify_discord "✅ {label} Backup Completed" 3066993 "$SUMMARY"
exit 0
"""


# ── Helper files (decided with the owner 2026-12-18): a job's folders, destinations, password files and excludes in
# plain files beside its script, one per line, read by bm_read_list — a name is never bash code, and never quoted in.
BORG_HELPERS = {
    "sources": "the folders to back up",
    "repos": "the destinations (Borg repositories), in order",
    "passfiles": "each destination's password file, in the same order",
    "crumbdests": "each destination's folder on this computer whose breadcrumb is checked (empty line: none)",
    "excludes": "what's left out: Borg's own patterns, read by borg --exclude-from",
    "emptyskip": "what the \"folder emptied\" check doesn't count as a file (find arguments, one per line)",
}
KOPIA_HELPERS = {
    "sources": BORG_HELPERS["sources"],
    "repos": "the destinations (Kopia repositories), in order",
    "passfiles": BORG_HELPERS["passfiles"],
    "excludes": "what's left out of every folder: Kopia's own rules",
    "folderexcludes": "what's left out of one folder only: a line with the folder, then a line with the rule",
    "emptyskip": BORG_HELPERS["emptyskip"],
    "emptyprune": "folders the \"folder emptied\" check doesn't look into (find arguments, one per line)",
}
TAR_HELPERS = {
    "sources": BORG_HELPERS["sources"],
    "repos": "the destinations (folders or cloud addresses), in order",
    "passfiles": "the password file of encrypted archives (or: not encrypted)",
    "crumbdests": BORG_HELPERS["crumbdests"],
    "excludes": "what's left out: tar's own options, one per line",
    "emptyskip": BORG_HELPERS["emptyskip"],
}
ENGINE_HELPERS = {"borg": BORG_HELPERS, "kopia": KOPIA_HELPERS, "tar": TAR_HELPERS}
# (the script's list for each file; Borg reads its .excludes itself)
HELPER_LISTS = {"sources": "SOURCE_DIRS", "repos": "REPOS", "passfiles": "PASS_FILES", "crumbdests": "CRUMB_DST_PATHS", "excludes": "EXCLUDE_LINES",
                "folderexcludes": "FOLDER_EXCLUDES", "emptyskip": "SRC_EMPTY_SKIP", "emptyprune": "SRC_EMPTY_PRUNE"}
# (these can't be empty in a job that runs: one that is was cut off by a power cut — the Doctor says so)
BORG_HELPERS_NEVER_EMPTY = ("sources", "repos", "passfiles")
TAR_NOT_ENCRYPTED = "(not encrypted)"


def backup_helper_paths(engine: str, slug: str) -> list[Path]:
    """A backup job's helper files (restic's: restic_helper_paths)."""
    return [helper_path(backup_script_path(engine, slug), k) for k in ENGINE_HELPERS.get(engine, ())]


def _borg_exclude_forms(ex: str) -> list[str]:
    """(borg matches whole paths, without their first /: a pattern that doesn't start at / — a bare name, or
    .local/share/Trash — matches anywhere, as restic's does. With a / in it, also as it stands: home/alex/videos is
    a whole path to borg, and "*/home/alex/videos" alone never matches it — round 7)"""
    if ex.startswith(("/", "*")) or re.match(r"(fm|sh|re|pp|pf):", ex):
        return [ex]
    return [ex, "*/" + ex] if "/" in ex else ["*/" + ex]


def borg_exclude_lines(job: dict) -> list[str]:
    """The job's excludes as lines of borg's --exclude-from file, meaning exactly what --exclude PATTERN meant (borg reads
    both with the same parser; checked with borg 1.2.8). The file's own rules: each line is stripped of spaces (excl_list
    already strips them) and a line starting with # is a comment — so such a pattern gets borg's default style written
    in front (fm:), which is what it had on the command line."""
    return [("fm:" + p if p.startswith("#") else p) for ex in excl_list(job.get("excludes", "")) for p in _borg_exclude_forms(ex)]


def _not_utf8(name: str) -> bool:
    try:
        name.encode("utf-8")
        return False
    except UnicodeEncodeError:
        return True


def borg_names_problem(sources: list[str], excludes, repos=(), pass_files=()) -> str:
    """'' or why a Borg job can't be saved with these names: one with a line break can't be a line of its helper files;
    one that isn't UTF-8 makes Borg 1.2 stop with an error (on the command line and in an exclude file) at every run."""
    lb = line_break_problem([*sources, *excl_list(excludes), *repos, *pass_files])
    if lb:
        return lb
    for n in [*sources, *excl_list(excludes)]:
        if _not_utf8(n):
            show = n.encode("utf-8", "surrogateescape").decode("utf-8", "replace")
            return (f"Borg can't back up or leave out “{show}”: its name has characters that aren't UTF-8 text (shown as �), "
                    "and Borg stops with an error on such a name. Back up the folder it's in instead, or give it a new name "
                    "first (e.g. with a file manager).")
    return ""


def borg_helper_texts(job: dict) -> dict[str, str]:
    """What each of a Borg job's helper files holds (helper_text: one value per line, as written)."""
    repos = restic_repos(job)
    return {"sources": helper_text(job_sources(job)),
            "repos": helper_text(r["repo"] for r in repos),
            "passfiles": helper_text(r["password_file"] for r in repos),
            "crumbdests": helper_text(crumb_dst_paths("borg", job)),
            "excludes": helper_text(borg_exclude_lines(job)),
            "emptyskip": helper_text(src_empty_skip_args(job, "borg")[0])}


def kopia_helper_texts(job: dict) -> dict[str, str]:
    repos = restic_repos(job)
    common, per = kopia_rules_per_source(job)      # (a VM's live-backup overlays: in the job that makes them)
    skip, prune = src_empty_skip_args(job, "kopia")
    return {"sources": helper_text(job_sources(job)),
            "repos": helper_text(r["repo"] for r in repos),
            "passfiles": helper_text(r["password_file"] for r in repos),
            "excludes": helper_text(common),
            "folderexcludes": helper_text(x for s, rules in per.items() for r in rules for x in (s, r)),
            "emptyskip": helper_text(skip),
            "emptyprune": helper_text(prune)}


def tar_helper_texts(job: dict) -> dict[str, str]:
    return {"sources": helper_text(job_sources(job)),
            "repos": helper_text(r["repo"] for r in restic_repos(job)),
            "passfiles": helper_text([(job.get("password_file") or "") if job.get("encrypt") else TAR_NOT_ENCRYPTED]),
            "crumbdests": helper_text(crumb_dst_paths("tar", job)),
            "excludes": helper_text(tar_exclude_options(job)),
            "emptyskip": helper_text(src_empty_skip_args(job, "tar")[0])}


def job_list_texts(state: dict, kind: str, job: dict) -> dict[str, str]:
    """What each small file beside a job's script ought to hold, for every kind that has them: the one place to ask. ("" = empty is right;
    {} = this kind has none.)"""
    if kind == "sync":
        return sync_helper_files(state, job)
    return {"restic": restic_helpers, "borg": borg_helper_texts, "kopia": kopia_helper_texts, "tar": tar_helper_texts}.get(kind, lambda _j: {})(job)


def engine_names_problem(job: dict) -> str:
    """'' or why this job can't be saved with these names (each must fit on one line of a helper file)."""
    repos = restic_repos(job)
    passes = [r.get("password_file") or "" for r in repos] + [job.get("password_file") or ""]
    if job["engine"] == "borg":
        return borg_names_problem(job_sources(job), job.get("excludes", ""), [r["repo"] for r in repos], passes)
    return line_break_problem([*job_sources(job), *excl_list(job.get("excludes", "")), *(r["repo"] for r in repos), *passes])


def engine_lists_bash(engine: str, slug: str, tools: tuple = ()) -> tuple[str, str]:
    """tools: the programs a run needs (for --check). For _backup_script_preamble: (read the helper files, stop the run when one couldn't be read)."""
    stem = str(backup_script_path(engine, slug))[:-3]
    kinds = ENGINE_HELPERS[engine]
    names = "\n".join(f"#   {os.path.basename(stem)}.{k:<10} {what}" for k, what in kinds.items())
    lines = "\n".join(f'bm_read_list {HELPER_LISTS[k]} "$BM_LISTS.{k}" || BM_LIST_FAIL+=" {k}"' for k in kinds if (engine, k) != ("borg", "excludes"))
    if engine == "borg":
        lines += """
[[ -f "$BM_LISTS.excludes" && -r "$BM_LISTS.excludes" ]] || { echo "❌ $BM_LISTS.excludes is missing or can't be read - save the job again in Backup Manager" >&2; BM_LIST_FAIL+=" excludes"; }"""
    read = f"""# This job's folders, destinations and excludes are in files beside this script, one per line, read exactly as written
# (never bash code). Edit them in Backup Manager — or by hand, one per line, then save the job there once:
{names}
BM_LISTS={shlex.quote(stem)}
{BM_READ_LIST_BASH.strip()}
BM_LIST_FAIL=""
{lines}
[[ -z "$BM_LIST_FAIL" ]] && (( ${{#SOURCE_DIRS[@]}} == 0 )) && BM_LIST_FAIL=" sources (it lists no folder)"
[[ -z "$BM_LIST_FAIL" ]] && (( ${{#REPOS[@]}} == 0 )) && BM_LIST_FAIL=" repos (it lists no destination)"
SOURCE_DIR="${{SOURCE_DIRS[*]}}"   # for messages
TARGET_DISPLAY=$(printf '%s, ' "${{REPOS[@]}}"); TARGET_DISPLAY="${{TARGET_DISPLAY%, }}"
{check_mode_bash(*(tools or (engine,)))}"""
    check = """if [[ -n "$BM_LIST_FAIL" ]]; then   # (never a run with an empty list, or the one from before)
    log_line "ERROR: this job's list file(s) are missing, empty or can't be read:$BM_LIST_FAIL (beside $0) - not backed up. Save the job again in Backup Manager (Enter on it › ✏️ Edit › Save) to write them."
    [[ "${BM_MODE:-}" == --* ]] || notify_discord "⚠️ Backup Didn't Run" 15158332 "This job's list file(s) are missing, empty or can't be read:$BM_LIST_FAIL - nothing was backed up. Save the job again in Backup Manager to write them."
    exit 1
fi
"""
    return read, check


def _borg_script_body(job: dict) -> str:
    slug = job["name"]
    repos = restic_repos(job)
    prefixes = [r.get("tag") or slug for r in repos]   # a merged-in repository keeps its old job's archive names
    keeps = [" ".join(str(int(r.get(k, job.get(k, d)) or 0)) for k, d in (("keep_daily", 7), ("keep_weekly", 4),
                                                                          ("keep_monthly", 6), ("keep_yearly", 0)))
             for r in repos]
    return f"""
JOB_SLUG="{slug}"
# (REPOS and PASS_FILES: read from this job's .repos and .passfiles at the top)
ALLOW_INITS=({" ".join("0" if r.get("import_existing") else "1" for r in repos)})   # 0 = existing: never init
PREFIXES=({_bash_array(prefixes)})   # archive names per repository: <prefix>-<date>
KEEPS=({_bash_array(keeps)})   # daily weekly monthly yearly, per repository
N_REPOS=${{#REPOS[@]}}
# Never block on interactive questions inside a timer.
# (a connection that dies mid-run is noticed within ~3 minutes — else the run hangs forever, holding its lock,
# and every later run is skipped)
export BORG_RSH="ssh -o BatchMode=yes -o ServerAliveInterval=30 -o ServerAliveCountMax=6"
export BORG_RELOCATED_REPO_ACCESS_IS_OK=yes
KEEP_DAILY={int(job.get('keep_daily', 7))}
KEEP_WEEKLY={int(job.get('keep_weekly', 4))}
KEEP_MONTHLY={int(job.get('keep_monthly', 6))}
KEEP_YEARLY={int(job.get('keep_yearly', 0) or 0)}

use_repo() {{
    export BORG_REPO="${{REPOS[$1]}}"
    export BORG_PASSPHRASE="$(cat "${{PASS_FILES[$1]}}" 2>/dev/null)"
    ALLOW_INIT="${{ALLOW_INITS[$1]}}"
    # (an existing repository you added may be one without encryption: Borg asks about those, and a timer can't answer)
    unset BORG_UNKNOWN_UNENCRYPTED_REPO_ACCESS_IS_OK
    [[ "$ALLOW_INIT" == 0 ]] && export BORG_UNKNOWN_UNENCRYPTED_REPO_ACCESS_IS_OK=yes
    TARGET_NAME="$BORG_REPO"
    PREFIX="${{PREFIXES[$1]:-{slug}}}"
    read -r KEEP_DAILY KEEP_WEEKLY KEEP_MONTHLY KEEP_YEARLY <<<"${{KEEPS[$1]:-$KEEP_DAILY $KEEP_WEEKLY $KEEP_MONTHLY $KEEP_YEARLY}}"
}}

{BORG_CACHE_BASH}
repo_ready() {{
    # (no password = no backup: an empty one would make a repository anyone can open — a lost or truncated password
    # file must never turn into that)
    if [[ -z "${{BORG_PASSPHRASE:-}}" ]]; then
        log_line "ERROR: the password file for $TARGET_NAME is missing or empty - not backed up (a repository must never be made or opened without its password)."
        notify_discord "⚠️ Borg password missing" 15158332 "The password file for $TARGET_NAME is missing or empty - nothing was backed up. Put it back (your Disaster-Recovery copy), or Enter on the job › 🔑 Password & keys."
        return 1
    fi
    local OUT RC
    # (another computer, or a long check, may be using it: waited for like the backup itself — not "unreachable")
{borg_unlock_bash('"' + _bash_dq(str(HOOKS_DIR)) + '/borg-backup-$JOB_SLUG.unlock"', "borg", "    ", raw=True)}
    OUT=$(borg info --lock-wait 600 "$BORG_REPO" 2>&1 >/dev/null)
    RC=$?
    if (( RC != 0 )) && bm_borg_cache_aside "$OUT"; then OUT=$(borg info --lock-wait 600 "$BORG_REPO" 2>&1 >/dev/null); RC=$?; fi
    [[ $RC -eq 0 ]] && {{ : > "$(opened_note)"; return 0; }}
    # (a folder that holds nothing but the note backupmanager put there when the job was saved: still a new one — Borg
    # takes only an empty folder)
    if [[ "$1" == "create" && "$ALLOW_INIT" == "1" && "$BORG_REPO" == /* && "$OUT" == *"not a valid repository"* && \
          "$(ls -A -- "$BORG_REPO" 2>/dev/null)" == "{CRUMB_NAME}" ]] && ! [[ -e "$(opened_note)" ]]; then
        rm -f -- "$BORG_REPO/{CRUMB_NAME}"
        OUT="does not exist"
    fi
    if grep -qE "Failed to create/acquire the lock .*\\(timeout\\)" <<< "$OUT"; then   # (only "busy": not a full or read-only disk)
        log_line "Borg repository $BORG_REPO is in use (locked) for over 10 minutes - not backed up this time: $OUT"
        notify_discord "⚠️ Borg repository busy" 15105570 "It was locked for over 10 minutes (another backup, a check, or a run that was cut off - Enter on the job › 🛠 Upkeep › 🔓 Unlock if nothing is running). Not backed up this time."
        return 1
    fi
    if grep -qi "does not exist" <<< "$OUT"; then
        if [[ "$1" == "create" && "$ALLOW_INIT" == "1" ]]; then
            opened_before && return 1
            log_line "Initializing new Borg repository at $BORG_REPO (repokey-blake2)..."
            if borg init --encryption=repokey-blake2 "$BORG_REPO" >>"$RUN_LOG" 2>&1; then
                : > "$(opened_note)"
                return 0
            fi
            notify_discord "⚠️ Borg Init Failed" 15158332 "$(tail -n 5 "$RUN_LOG")"
            return 1
        fi
        log_line "Borg repository $BORG_REPO does not exist (yet)."
        return 1
    fi
    log_line "ERROR: cannot open Borg repository $BORG_REPO (exit $RC): $OUT"
    notify_discord "⚠️ Borg Repository Unreachable" 15158332 "$OUT$(bm_step)"
    return 1
}}

# Borg (1.2, 1.4) takes "no space left" on a drive of this computer, in the middle of a file, for a file it can't read: it goes
# on, and finishes a broken backup. With some space kept free it finishes nothing then, and what it wrote is taken back. (Over
# SSH the server's error ends the run.) A number of your own is left alone.
BORG_ROOM=64M
borg_keeps_room() {{ grep -qE '^additional_free_space *= *0*[1-9]' "$BORG_REPO/config" 2>/dev/null; }}
borg_room() {{ borg config --lock-wait 600 "$BORG_REPO" additional_free_space "$1" 2>&1; }}

backup_current() {{
    local NETX=() M FROM OUT
    if [[ "$BORG_REPO" == /* ]] && ! borg_keeps_room && ! OUT=$(borg_room "$BORG_ROOM"); then
        log_line "Couldn't tell Borg to keep $BORG_ROOM free on that drive: $OUT"
        grep -qiE 'no space left|quota exceeded' <<< "$OUT" && return 2
    fi
    while IFS= LC_ALL=C read -r M; do NETX+=(--exclude "pp:$M"); done < <(net_mount_note)
    # (Borg leaves out only the repository it writes to: this job's other ones were saved into it, whole, at every run)
    while IFS= LC_ALL=C read -r M; do
        [[ -n "$M" ]] || continue
        log_line "Left out (this job's own repository): $M"
        NETX+=(--exclude "pp:$M")
    done < <(bm_dests_inside "${{SOURCE_DIRS[@]}}")
    # (its name is this second: two runs in the same one — Backup Now right after a timer's on a fast computer — made the second fail)
    if borg list --lock-wait 600 --short --glob-archives "$PREFIX-$(date +%Y-%m-%dT%H:%M)*" "$BORG_REPO" 2>/dev/null | grep -qF -- "$(date +%Y-%m-%dT%H:%M:%S)"; then sleep 1.1; fi
    # (--lock-wait: a repository another computer is backing up to right now is waited for (10 minutes), not failed
    # after borg's default of one second)
    # (your excludes: in this job's .excludes file; the folders after "--": a name that starts with - is a folder, not an option)
    FROM=$(( $(wc -l 2>/dev/null < "$RUN_LOG" || echo 0) + 1 ))
    borg create --lock-wait 600 --stats --compression zstd,6 --exclude-caches "${{NETX[@]}}" \\
        --exclude "*/.sync" --exclude "*/{CRUMB_NAME}"{' --exclude "*.bm-backup"' if vm_overlay_excluded(job) else ''} \\
        --exclude-from "$BM_LISTS.excludes" \\
        "$BORG_REPO::$PREFIX-{{now:%Y-%m-%dT%H:%M:%S}}" -- "${{SOURCE_DIRS[@]}}" >>"$RUN_LOG" 2>&1
    local RC=$?
    # borg: 0 = ok, 1 = warning (e.g. a file changed while reading), >=2 = error
    # (reading a file never needs space: this is the repository's drive, or its quota, and the backup isn't whole)
    if (( RC == 1 )) && tail -n +"$FROM" "$RUN_LOG" | grep -qE ': \\[Errno (28|122)\\] '; then
        log_line "The drive of $BORG_REPO filled up while Borg was writing: this backup isn't whole, and doesn't count."
        return 2
    fi
    (( RC == 1 )) && BACKUP_NOTE="⚠️ finished with warnings (Borg exit 1: a file changed or couldn't be read) - see the log"
    (( RC >= 2 )) && return $RC
    return 0
}}

prune_current() {{
    local FROM RC
    FROM=$(( $(wc -l 2>/dev/null < "$RUN_LOG" || echo 0) + 1 ))
    borg_thin && return 0
    RC=$?
    # (a full drive: the space kept free is what Borg needs to remove anything. Lent to it for this, and set again after)
    [[ "$BORG_REPO" == /* ]] && grep -qxE "additional_free_space *= *$BORG_ROOM" "$BORG_REPO/config" 2>/dev/null \
        && tail -n +"$FROM" "$RUN_LOG" | grep -q 'Insufficient free space to complete' || return $RC
    log_line "That drive is nearly full: removing old archives with the space Borg keeps free for this..."
    borg_room 0 >>"$RUN_LOG" || return $RC
    borg_thin
    RC=$?
    borg_room "$BORG_ROOM" >>"$RUN_LOG"      # (failing here: the next backup sets it)
    return $RC
}}

borg_thin() {{
    # Only this job's archives (prefix match) are pruned; others in a shared repo are untouched.
    log_line "Applying retention on $BORG_REPO (daily=$KEEP_DAILY, weekly=$KEEP_WEEKLY, monthly=$KEEP_MONTHLY, yearly=${{KEEP_YEARLY:-0}})..."
    borg prune --lock-wait 600 --list --glob-archives "$PREFIX$BORG_GLOB_SUFFIX" \\
        --keep-daily "$KEEP_DAILY" --keep-weekly "$KEEP_WEEKLY" --keep-monthly "$KEEP_MONTHLY" \\
        --keep-yearly "${{KEEP_YEARLY:-0}}" >>"$RUN_LOG" 2>&1
    local RC=$?
    # (compact is what frees the space: failing, the repository grows for ever)
    borg compact --lock-wait 600 "$BORG_REPO" >>"$RUN_LOG" 2>&1 || {{ log_line "Freeing the space of removed archives (borg compact) failed."; RC=1; }}
    return $RC
}}

BORG_GLOB_SUFFIX='-[0-9][0-9][0-9][0-9]-[0-9][0-9]-[0-9][0-9]T*'   # (exactly what retention prunes)
clock_odd() {{ borg list --lock-wait 600 --json --last 1 --glob-archives "$PREFIX$BORG_GLOB_SUFFIX" "$BORG_REPO" 2>/dev/null | bm_clock_odd; }}
back_times() {{ borg list --lock-wait 600 --format '{{time:%s}}{{TAB}}{{archive}}{{NL}}' --glob-archives "$PREFIX$BORG_GLOB_SUFFIX" "$BORG_REPO" 2>/dev/null; }}
back_same() {{   # ID NEWEST FOLDER → true when the newest holds every file of that folder the older one has (not told: false)
    local OUT RC; OUT=$(mktemp) || return 1
    borg diff --lock-wait 600 "$BORG_REPO::$1" "$2" >"$OUT" 2>/dev/null; RC=$?
    F=" ${{3#/}}" LC_ALL=C awk 'BEGIN {{ p = ENVIRON["F"]; sub(/[/]+$/, "", p) }} /^removed / && index($0, p "/") {{ f = 1 }} END {{ exit f }}' "$OUT" || RC=2
    rm -f -- "$OUT"
    (( RC < 2 ))
}}
others_here() {{   # the other computers whose archives carry this job's names (borg records each archive's host)
    local H ME OUT OWN; ME=$(hostname 2>/dev/null || cat /proc/sys/kernel/hostname 2>/dev/null); ME=${{ME%%.*}}
    # (names this computer had before — renamed, reinstalled: marked as its own, see others_fix)
    OWN="$LOG_DIR/.$PREFIX.own-hosts"
    # (couldn't ask: nothing removed — the safe side)
    OUT=$(borg list --lock-wait 600 --format '{{hostname}}{{NL}}' --glob-archives "$PREFIX$BORG_GLOB_SUFFIX" "$BORG_REPO" 2>/dev/null) || \
        {{ echo "unknown (couldn't list the archives)"; return 0; }}
    printf '%s\n' "$OUT" | sort -u | while LC_ALL=C read -r H; do
        if [[ -n "$H" && -n "$ME" && "${{H%%.*}}" != "$ME" ]] && ! grep -qxF -- "${{H%%.*}}" "$OWN" 2>/dev/null; then echo "$H"; fi
    done | head -n 3 | paste -sd ' '
    return 0
}}
others_fix() {{ echo "see which archives are whose: borg list --format '{{archive}} {{hostname}}{{NL}}' --glob-archives '$PREFIX$BORG_GLOB_SUFFIX' $BORG_REPO - and if those really are this computer's (it had another name), mark that name as its own: echo NAME >> $LOG_DIR/.$PREFIX.own-hosts"; }}
list_current() {{ borg list "$BORG_REPO"; }}
restore_current() {{ cd "$2" && borg extract --list "$BORG_REPO::$1"; }}
""" + _engine_driver("Borg", "archives")


def _empty_dir(p: str) -> bool:
    try:
        return not os.listdir(p)
    except OSError:
        return False


def _kopia_connected_to(cfg: Path, repo: str) -> bool | None:
    """Does this Kopia connection file lead to that repository (its address is written in it)? None: there's none, or it
    can't be read."""
    # (~ and // are the same place: taken for another one, the run and the app looked for different connection files)
    same = lambda p: os.path.normpath(os.path.expanduser(p))  # noqa: E731
    where = same(repo[len("rclone:"):] if repo.startswith("rclone:") else repo)
    try:
        conf = json.loads(cfg.read_text())["storage"]["config"]
        return where in [same(v) for v in conf.values() if isinstance(v, str) and v]
    except (OSError, ValueError, KeyError, TypeError, AttributeError):
        return None


def kopia_config_path(job: dict, repo: str) -> Path:
    """Kopia keeps one connection file per repository. The main one is named after its repository too: a job whose
    destination changed then has no connection to the old one and connects to the new one (with its password) —
    before, `kopia repository status` found the old connection and every backup, check and restore quietly went on
    to the old repository."""
    import hashlib
    kd = CONFIG_DIR / "kopia"
    h = hashlib.sha256(repo.encode()).hexdigest()[:12]
    if repo != job.get("repo"):
        # (named after the address, cut to 48 letters: two long ones that start the same got ONE connection — the second
        # place never got a backup, and every run said it did. The first keeps the plain name, the others add the hash)
        slug = slugify(repo, "repo")
        plain = kd / f"{job['name']}--{slug}.config"
        same = [r["repo"] for r in job.get("extra_repos") or [] if r.get("repo") and slugify(r["repo"], "repo") == slug]
        if (same and same[0] != repo) or _kopia_connected_to(plain, repo) is False:
            return kd / f"{job['name']}--{slug}-{h}.config"
        return plain
    path = kd / f"{job['name']}--main-{h}.config"
    legacy = kd / f"{job['name']}.config"
    if not path.exists() and _kopia_connected_to(legacy, repo):
        # (from before: kept under the new name only if it's a connection to this very repository; otherwise left alone,
        # and the job connects afresh)
        try:
            legacy.rename(path)
            pw = Path(str(legacy) + ".kopia-password")   # (kopia keeps its password next to it)
            if pw.exists():
                pw.rename(Path(str(path) + ".kopia-password"))
        except OSError:
            pass
    return path


def _kopia_keep(v) -> int:
    """A keep number for kopia: -1 (keep all) as a number far beyond any real count."""
    n = int(v or 0)
    return 100000 if n < 0 else n


def kopia_rules_per_source(job: dict) -> tuple[list[str], dict[str, list[str]]]:
    """(rules for every folder, {folder: rules for that one alone}). An exclude that is a full path inside one of the
    job's folders is a rule for that folder only (as "/rel", Kopia's anchored form); anything else — a name, a glob,
    an older "/build" saved before full paths — applies to every folder, as it always did."""
    srcs = [s.rstrip("/") or "/" for s in job_sources(job)]
    common = [".sync", CRUMB_NAME] + (["*.bm-backup"] if vm_overlay_excluded(job) else [])
    per: dict[str, list[str]] = {}
    for ex in excl_list(job.get("excludes", "")):
        owner = max((s for s in srcs if ex.startswith(s.rstrip("/") + "/")), key=len, default="")
        if ex.startswith("/") and owner:
            per.setdefault(owner, []).append("/" + ex[len(owner.rstrip("/")) + 1:].rstrip("/"))
        else:
            common.append(ex)
    return common, per


def _kopia_script_body(job: dict) -> str:
    slug = job["name"]
    repos = restic_repos(job)
    return f"""
JOB_SLUG="{slug}"
# (REPOS and PASS_FILES: read from this job's .repos and .passfiles at the top)
CONFIGS=({_bash_array([str(kopia_config_path(job, r['repo'])) for r in repos])})
ALLOW_CREATES=({" ".join("0" if r.get("import_existing") else "1" for r in repos)})   # 0 = existing: never create
N_REPOS=${{#REPOS[@]}}
export KOPIA_CHECK_FOR_UPDATES=false

use_repo() {{
    export KOPIA_CONFIG_PATH="${{CONFIGS[$1]}}"
    export KOPIA_PASSWORD="$(cat "${{PASS_FILES[$1]}}" 2>/dev/null)"
    REPO_SPEC="${{REPOS[$1]}}"
    ALLOW_CREATE="${{ALLOW_CREATES[$1]}}"
    TARGET_NAME="$REPO_SPEC"
    mkdir -p "$(dirname "$KOPIA_CONFIG_PATH")"
    if [[ "$REPO_SPEC" == rclone:* ]]; then
        REPO_ARGS=(rclone --remote-path="${{REPO_SPEC#rclone:}}")
    else
        REPO_ARGS=(filesystem --path="$REPO_SPEC")
    fi
}}

repo_ready() {{
    # (no password = no backup: an empty one would make a repository anyone can open — a lost or truncated password
    # file must never turn into that)
    if [[ -z "${{KOPIA_PASSWORD:-}}" ]]; then
        log_line "ERROR: the password file for $TARGET_NAME is missing or empty - not backed up (a repository must never be made or opened without its password)."
        notify_discord "⚠️ Kopia password missing" 15158332 "The password file for $TARGET_NAME is missing or empty - nothing was backed up. Put it back (your Disaster-Recovery copy), or Enter on the job › 🔑 Password & keys."
        return 1
    fi
    # (Kopia answers from its own cache for a quarter of an hour, also when the folder is empty: looked at on the disk)
    if [[ "$REPO_SPEC" == /* ]] && ! compgen -G "${{REPO_SPEC%/}}/kopia.repository*" >/dev/null && \
       [[ ! -e "${{REPO_SPEC%/}}/kopia.repository.f" && -e "$(opened_note)" ]]; then
        opened_before
        return 1
    fi
    kopia repository status >/dev/null 2>&1 && {{ : > "$(opened_note)"; return 0; }}
    local OUT
    OUT=$(kopia repository connect "${{REPO_ARGS[@]}}" 2>&1) && {{ : > "$(opened_note)"; return 0; }}
    if grep -qi "not initialized" <<< "$OUT"; then
        if [[ "$1" == "create" && "$ALLOW_CREATE" == "1" ]]; then
            opened_before && return 1
            log_line "Creating new Kopia repository at $REPO_SPEC..."
            [[ "$REPO_SPEC" != rclone:* ]] && mkdir -p "$REPO_SPEC"
            if kopia repository create "${{REPO_ARGS[@]}}" >>"$RUN_LOG" 2>&1; then
                : > "$(opened_note)"
                return 0
            fi
            notify_discord "⚠️ Kopia Repository Create Failed" 15158332 "$(tail -n 5 "$RUN_LOG")"
            return 1
        fi
        log_line "Kopia repository at $REPO_SPEC is not initialised."
        return 1
    fi
    log_line "ERROR: cannot connect to Kopia repository $REPO_SPEC: $OUT"
    notify_discord "⚠️ Kopia Repository Unreachable" 15158332 "$OUT$(bm_step)"
    return 1
}}

kopia_saved() {{   # LINE → every snapshot Kopia said it created, from that line of the log on, is in the repository
    local IDS ID HAVE
    tail -n +"$1" "$RUN_LOG" | grep -qE "^(flush error|error flushing)" && return 1
    IDS=$(tail -n +"$1" "$RUN_LOG" | sed -nE 's/.*Created snapshot with root [^ ]+ and ID ([0-9a-f]+).*/\\1/p')
    HAVE=$(kopia snapshot list --all --show-identical --json 2>/dev/null) && [[ -n "$IDS" ]] || return 1
    for ID in $IDS; do grep -qF -- "\"$ID\"" <<< "$HAVE" || return 1; done
}}
backup_current() {{
    local S M R OLD EVER WAS FIRST FOREIGN NOW
    local -a NETS=()
    mapfile -t NETS < <(net_mount_note; bm_dests_inside "${{SOURCE_DIRS[@]}}")   # (and its own repositories)
    # (Kopia thins old snapshots by itself right after making one: with the folders EMPTY (deleted by mistake?) the
    # empty snapshot would push the good ones out — so this run keeps every one; the next normal run sets it back)
    local KL={1 if any(int(job.get(k, d) or 0) for k, d in (("keep_daily", 7), ("keep_weekly", 4), ("keep_monthly", 6), ("keep_yearly", 0))) else 999999}   # (every keep number 0: no rule, so all are kept)
    [[ "$SRC_EMPTY" == 1 ]] && ! bm_away_over "$(bm_since_file "$TARGET_NAME")" "${{SRC_EMPTIED[@]}}" && KL=999999
    # (the first run with files again, and 30 days from then when some are missing: looked at after it — see bm_back_engine)
    [[ -n "$(bm_since_back "$TARGET_NAME")" || -n "$(bm_kept_ids "$TARGET_NAME")" ]] && KL=999999
    # (one dated later than now — the clock was, or is, wrong: every one is kept until that's past)
    for S in "${{SOURCE_DIRS[@]}}"; do
        M=$(kopia snapshot list --json "$S" 2>/dev/null | bm_clock_odd); [[ -n "$M" ]] || continue
        KL=999999
        log_line "WARNING: a snapshot of $S on $TARGET_NAME is dated ${{M#* }}, later than now - old snapshots are kept, not thinned"
        NOTES+=$'\n'"🕰 $TARGET_NAME: a snapshot of $S (${{M%% *}}) is dated ${{M#* }}, and this computer says it's $(date '+%Y-%m-%d %H:%M'). Cleaning up by date would now delete the wrong ones, so nothing is removed. Is this computer's clock right? If it is, the clock was wrong when that one was made: delete just that one (kopia snapshot delete ${{M%% *}} --delete), or leave it - cleaning up starts again once that date has passed."
    done
    KL_AFTER=$KL      # (while the snapshot is made every one is kept: a drive can go just before it's read. prune_current sets the job's own rule)
    for S in "${{SOURCE_DIRS[@]}}"; do   # Kopia keeps a policy and snapshot history per folder
        kopia policy set "$S" --keep-latest 999999 --keep-hourly 0 \\
            --keep-daily {_kopia_keep(job.get('keep_daily', 7))} --keep-weekly {_kopia_keep(job.get('keep_weekly', 4))} \\
            --keep-monthly {_kopia_keep(job.get('keep_monthly', 6))} --keep-annual {_kopia_keep(job.get('keep_yearly', 0))} \\
            --compression={job.get('kopia_compression') or 'zstd'} >>"$RUN_LOG" 2>&1
        # ignore rules: only the ones this job added are changed (rules you set yourself in kopia stay); one
        # taken out of the job is removed again, so nothing stays left out by mistake
        # (what was set is noted for each destination: Kopia keeps its rules inside each repository. One note for all of
        # them made a rule taken out of the job go from the first destination only. EVER, the note from before, is kept as
        # everything this job ever set: what a destination without a note of its own may still hold)
        OLD="$LOG_DIR/.{slug}.kopia-ignores.$(printf '%s|%s' "$TARGET_NAME" "$S" | md5sum | cut -c1-12)"
        EVER="$LOG_DIR/.{slug}.kopia-ignores.$(printf '%s' "$S" | md5sum | cut -c1-12)"
        FIRST=1; WAS=/dev/null
        if [[ -f "$OLD" ]]; then WAS="$OLD"; FIRST=0; elif [[ -f "$EVER" ]]; then WAS="$EVER"; fi
        NOW=$(mktemp)
        {{ printf '%s\\n' "${{EXCLUDE_LINES[@]}}"
           # (rules for this one folder: a full path the job leaves out, inside it)
           for (( I = 0; I + 1 < ${{#FOLDER_EXCLUDES[@]}}; I += 2 )); do
               [[ "$S" == "${{FOLDER_EXCLUDES[I]}}" || "$S" == "${{FOLDER_EXCLUDES[I]}}/" ]] && printf '%s\\n' "${{FOLDER_EXCLUDES[I + 1]}}"
           done
           # (a mount inside this folder: its path from here, special characters escaped as Kopia reads them)
           for M in "${{NETS[@]}}"; do
               [[ "$M" == "${{S%/}}"/* ]] && printf '%s\\n' "${{M#"${{S%/}}"}}" | sed 's/[][*?\\]/\\\\&/g'
           done
        }} | sed '/^$/d' | LC_ALL=C sort -u > "$NOW"
        KOK=1
        if [[ "$WAS" != /dev/null ]]; then
            while IFS= LC_ALL=C read -r R; do kopia policy set "$S" --remove-ignore="$R" >>"$RUN_LOG" 2>&1 || KOK=0; done \\
                < <(LC_ALL=C comm -23 <(LC_ALL=C sort -u "$WAS") "$NOW")
        else
            kopia policy set "$S" --clear-ignore >>"$RUN_LOG" 2>&1 || KOK=0   # (first run since .113: all ours)
        fi
        while IFS= LC_ALL=C read -r R; do kopia policy set "$S" --add-ignore="$R" >>"$RUN_LOG" 2>&1 || KOK=0; done < "$NOW"
        # (rules that aren't this job's — yours, or ones an earlier version left in this destination — stay, but they're
        # said: what they leave out isn't in the backup. In the log at every run, in the alert the first time)
        FOREIGN=$(kopia policy show --json "$S" 2>/dev/null | python3 -I -c 'import json, sys
try: have = (json.load(sys.stdin).get("files") or {{}}).get("ignore") or []
except (ValueError, AttributeError): have = []
ours = set(open(sys.argv[1], encoding="utf-8", errors="surrogateescape").read().split("\\n"))
print(", ".join(repr(x) for x in have if x not in ours))' "$NOW" 2>/dev/null)
        if [[ -n "$FOREIGN" ]]; then
            log_line "NOTE: Kopia also leaves these out of $S on $TARGET_NAME, by rules this job didn't set: $FOREIGN"
            (( FIRST )) && NOTES+=$'\n'"⚠️ $TARGET_NAME: Kopia also leaves these out of $S, by rules this job doesn't have: $FOREIGN. Yours? Then all is well (this is said once). If not, take each one out: kopia --config-file='$KOPIA_CONFIG_PATH' policy set '$S' --remove-ignore='THE RULE'"
        fi
        # (remembered only when Kopia took every change — else the next run tries again)
        if (( KOK )); then
            {{ cat -- "$EVER" "$NOW" 2>/dev/null; :; }} | LC_ALL=C sort -u > "$EVER.new" && mv -f -- "$EVER.new" "$EVER" || rm -f -- "$EVER.new"
            mv -f -- "$NOW" "$OLD"
        else rm -f -- "$NOW"; fi
    done
    local KSEG KRC
    KSEG=$(( $(wc -l < "$RUN_LOG") + 1 ))
    kopia snapshot create "${{SOURCE_DIRS[@]}}" >>"$RUN_LOG" 2>&1; KRC=$?
    # Kopia says "failed" when a file couldn't be read — after saving the snapshot (and thinning old ones): every
    # folder's snapshot made → a backup with a warning, like restic's unreadable files (an "incomplete" one isn't)
    # (Kopia says "Created snapshot" before its last pieces are written: on a full disk that fails, and nothing was saved. So each one is
    # looked up in the repository)
    if (( KRC != 0 )) && (( $(tail -n +"$KSEG" "$RUN_LOG" | grep -c "Created snapshot with root") >= ${{#SOURCE_DIRS[@]}} )); then
        if ! kopia_saved "$KSEG"; then
            log_line "ERROR: Kopia couldn't write the new snapshots away in $TARGET_NAME: they aren't in the repository"
            return $KRC
        fi
        BACKUP_NOTE="⚠️ saved, but some files couldn't be read - see the log"
        return 0
    fi
    return $KRC
}}

clock_odd() {{ :; }}     # (kopia thins as it makes a snapshot: looked at before, in backup_current)
back_times() {{   # FOLDER
    kopia snapshot list --json "$1" 2>/dev/null | python3 -I -c 'import json, re, sys
from datetime import datetime
for x in json.load(sys.stdin) or []:
    t = re.sub(r"[.][0-9]+", "", x.get("startTime", "")).replace("Z", "+00:00")
    print(int(datetime.fromisoformat(t).timestamp()), x["id"], sep="\\t")' 2>/dev/null
}}
back_same() {{   # ID NEWEST → true when the newest holds every file the older one has (not told: false)
    local OUT; OUT=$(kopia diff "$1" "$2" 2>/dev/null) || return 1
    ! grep -q '^removed ' <<<"$OUT"
}}
others_here() {{ :; }}   # (kopia keeps each computer's snapshots apart by itself: user@host)
others_fix() {{ :; }}
prune_current() {{
    local S RC=0
    for S in "${{SOURCE_DIRS[@]}}"; do
        # (after a backup: the job's own rule again, see backup_current. By hand: as the last run left it)
        if [[ -n "${{KL_AFTER:-}}" ]]; then kopia policy set "$S" --keep-latest "$KL_AFTER" >>"$RUN_LOG" 2>&1 || {{ RC=$?; continue; }}; fi
        kopia snapshot expire "$S" --delete >>"$RUN_LOG" 2>&1 || RC=$?
    done
    kopia maintenance run >>"$RUN_LOG" 2>&1
    return $RC
}}

list_current() {{ kopia snapshot list --all --json; }}
restore_current() {{ kopia snapshot restore "$1" "$2"; }}
""" + _engine_driver("Kopia", "snapshots")


def tar_slash_excludes(excludes: list[str], srcs: list[str], top: str) -> tuple[list[str], list[str]]:
    """Excludes with a / at the end (node_modules/, as .gitignore has it) as tar takes them: (match anywhere, match from the
    archive's top). tar matches nothing with that / there, so the folder was in every archive. Just cut off, such a
    pattern took more than it said: data/ in a job for …/data matched the job's own folder (an empty archive), */ matched
    everything, .*/ files like .env too."""
    free, fixed = [], []
    for ex in excludes:
        x = ex.rstrip("/")
        if x == ex or x.startswith("/"):
            free += [x] if x else []
            continue
        if not re.sub(r"[*?/]", "", x) and "*" in x:     # (*/ : every folder there is — nobody's backup should be that)
            continue
        tail = "/*" if re.search(r"[*?\[]", x) else ""    # (with a wildcard: what's in such folders, never files of that name)
        names = [s[len(top):].strip("/").split("/") for s in srcs]
        if any(fnmatch.fnmatchcase("/".join(n[i:j]), x) for n in names for i in range(len(n)) for j in range(i + 1, len(n) + 1)):
            inner = re.sub(r"^(\*\*/)+", "", x)
            for n in names:
                lit = re.sub(r"([\[\]*?\\])", r"\\\1", "/".join(n))
                fixed += [f"{lit}/{inner}{tail}", f"{lit}/*/{inner}{tail}"]
        else:
            free.append(x + tail)
    return free, fixed


def tar_exclude_options(job: dict) -> list[str]:
    """What the job leaves out, as tar's own options."""
    # (a full path inside a folder it backs up: as tar sees it — from the archive's top, anchored. Given as it was, it
    # matched nothing, and what you left out was in every archive)
    srcs = [os.path.expanduser(s).rstrip("/") for s in job_sources(job)]
    top = os.path.dirname(srcs[0]).rstrip("/") if len(srcs) == 1 else ""
    excludes, inside = tar_slash_excludes(excl_list(job.get("excludes", "")), srcs, top)
    owner = {ex: s for ex in excludes for s in srcs if ex.startswith(s + "/")}
    full = [ex for ex in excludes if ex in owner]
    flag = lambda x: "--exclude=" + x  # noqa: E731
    # (the job's own folder in it is a name, not a pattern: "Docs [old]")
    below_top = lambda ex: path_as_exclude("tar", owner[ex][len(top) + 1:]) + ex[len(owner[ex]):].rstrip("/")  # noqa: E731
    return [flag(ex) for ex in excludes if ex not in full] + \
        (["--anchored", *(flag(below_top(ex)) for ex in full), *map(flag, inside), "--no-anchored"] if full or inside else [])


def _tar_script_body(job: dict) -> str:
    slug = job["name"]
    comp = job.get("compression", "zstd")
    tar_extra = " --acls --xattrs --sparse" if job.get("keep_extra") else ""   # (hard links are always kept by tar)
    ext, comp_cmd, _ = TAR_COMPRESSION.get(comp, TAR_COMPRESSION["zstd"])
    encrypt = bool(job.get("encrypt"))
    full_ext = f".tar{ext}{'.gpg' if encrypt else ''}"
    repos = restic_repos(job)
    prefixes = [r.get("tag") or slug for r in repos]   # a merged-in destination keeps its old job's file names
    pats = ["^" + re.sub(r"([.\[\]()*+?^$|{}\\])", r"\\\1", p) +
            "-[0-9]{4}-[0-9]{2}-[0-9]{2}_[0-9]{2}-[0-9]{2}-[0-9]{2}[.](tar|tgz)([.](gz|zst|xz|bz2|lz4|gpg))*$"
            for p in prefixes]       # ($: a half-written .partial from a run that was cut off is never a kept archive)
    # (0 = no rule, so nothing is removed — as restic has it; it kept one and deleted the rest)
    keeps = [str(int(r.get("keep_last", job.get("keep_last", 5))) or 1000000) for r in repos]
    return f"""
JOB_SLUG="{slug}"
DESTS=("${{REPOS[@]}}")      # (read from this job's .repos at the top)
PREFIXES=({_bash_array(prefixes)})
PATTERNS=({" ".join(shlex.quote(x) for x in pats)})
KEEP_LASTS=({" ".join(keeps)})
N_REPOS=${{#DESTS[@]}}
KEEP_LAST={int(job.get('keep_last', 5)) or 1000000}
EXT="{full_ext}"
COMPRESS_CMD="{comp_cmd}"
ENCRYPT={1 if encrypt else 0}
PASS_FILE=""; [[ "$ENCRYPT" == 1 ]] && PASS_FILE="${{PASS_FILES[0]}}"
BUILT_TARGET=""   # the archive made for the first destination this run; the others get a copy of it

use_repo() {{
    DEST="${{DESTS[$1]}}"
    TARGET_NAME="$DEST"
    PREFIX="${{PREFIXES[$1]:-$JOB_SLUG}}"
    NAME_PATTERN="${{PATTERNS[$1]}}"
    KEEP_LAST="${{KEEP_LASTS[$1]:-$KEEP_LAST}}"
}}
is_remote() {{ [[ "$DEST" != /* && "$DEST" == *:* ]]; }}
dest_path() {{
    if [[ "$DEST" == *: ]]; then echo "$DEST$1"; else echo "${{DEST%/}}/$1"; fi
}}
repo_ready() {{
    if [[ "$ENCRYPT" == 1 && ! -s "$PASS_FILE" ]]; then
        log_line "ERROR: the password file $PASS_FILE is missing or empty - not backed up (encrypted archives need it)."
        notify_discord "⚠️ Archive password missing" 15158332 "The password file for this job is missing or empty - nothing was backed up. Put it back, or Enter on the job › 🔑 Password & keys."
        return 1
    fi
    if is_remote; then
        [[ "$1" == "create" ]] && rclone mkdir "$DEST" >>"$RUN_LOG" 2>&1
        if ! rclone lsf --max-depth 1 "$DEST" >/dev/null 2>>"$RUN_LOG"; then
            log_line "ERROR: can't reach $DEST"
            notify_discord "⚠️ Tar Destination Unreachable" 15158332 "Can't reach $DEST"
            return 1
        fi
    elif [[ "$1" == "create" ]]; then
        mkdir -p "$DEST" || return 1
    elif [[ ! -d "$DEST" ]]; then
        log_line "$DEST does not exist."
        return 1
    fi
    # (before a backup only: listing and restoring are gpg's to judge — never blocked here)
    [[ "$ENCRYPT" == 1 && "$1" == "create" ]] && ! pw_same && return 1
    return 0
}}
# (encrypted archives: a small file in the destination, encrypted with the password the first time — a password file
# changed later is noticed before any archive is made with it: archives under two passwords, and the older ones
# lost to whoever only has the new one)
pw_same() {{
    local GOT T RC PWCHECK="$PREFIX.pwcheck.gpg" HAVE=0   # (this destination's prefix: set by use_repo)
    # there or not — asked by listing (a failed read must never look like "none yet": it'd be replaced)
    if is_remote; then
        [[ -n "$(rclone lsf --files-only --max-depth 1 "$DEST" --include "/$PWCHECK" 2>/dev/null)" ]] && HAVE=1
    else
        [[ -e "$DEST/$PWCHECK" ]] && HAVE=1
        # (a power cut left it empty, or all zeros: it can't tell anything any more, and every backup stopped on it)
        if (( HAVE )) && [[ -r "$DEST/$PWCHECK" && -z "$(tr -d '\\0' < "$DEST/$PWCHECK" | head -c 1)" ]]; then
            HAVE=0; log_line "NOTE: $PWCHECK in $DEST was empty (a power cut?) - made again with the password as it is now"
        fi
    fi
    if (( HAVE )); then
        if is_remote; then GOT=$(rclone cat "$(dest_path "$PWCHECK")" 2>/dev/null | base64 -w0); RC=${{PIPESTATUS[0]}}
        else GOT=$(base64 -w0 < "$DEST/$PWCHECK" 2>/dev/null); RC=$?; fi
        if (( RC != 0 )) || [[ -z "$GOT" ]]; then
            log_line "ERROR: couldn't read $PWCHECK in $DEST (the password check) - not backed up this time; the next run tries again."
            notify_discord "⚠️ Tar backup skipped" 15158332 "Couldn't read $PWCHECK in $DEST (it checks the archives' password) - nothing was backed up this time. Check the destination; the next run tries again."
            return 1
        fi
        if [[ "$(printf '%s' "$GOT" | base64 -d | gpg --batch $BM_GPG_NC --yes --pinentry-mode loopback --passphrase-file "$PASS_FILE" -d 2>/dev/null)" == backupmanager-pwcheck ]]; then
            return 0
        fi
        # (changed in backupmanager on purpose: the old one was kept, and the check now takes the new one)
        if [[ -f "$PASS_FILE.changed" ]]; then
            log_line "The password was changed in backupmanager - archives made before need the old one (kept as $(cat "$PASS_FILE.changed" 2>/dev/null)); the check now takes the new one."
        else
            log_line "ERROR: the password file is not the one this destination's archives were made with - not backed up (the archives there would need two passwords)."
            notify_discord "⚠️ Archive password changed" 15158332 "The password in $PASS_FILE doesn't open this destination's archives - nothing was backed up, so the archives there don't end up under two passwords. Does another computer keep archives of a job with this same name there? Then give this job another name, and leave $PWCHECK alone. Otherwise put the old password back. If you changed it on purpose: remove $PWCHECK from $DEST (archives made before keep needing the OLD password - keep it somewhere safe), then run again."
            return 1
        fi
    fi
    # (made now — the first encrypted run, a job from before this check, or a change made on purpose: written whole,
    # under a temporary name first, so a cut-off write never leaves a damaged one that stops every backup)
    T=$(mktemp) || return 0
    printf 'backupmanager-pwcheck\n' | gpg --batch $BM_GPG_NC --yes --pinentry-mode loopback --passphrase-file "$PASS_FILE" --symmetric --cipher-algo AES256 -o - > "$T" 2>/dev/null
    if [[ -s "$T" ]]; then
        if is_remote; then
            rclone copyto "$T" "$(dest_path "$PWCHECK.partial")" >/dev/null 2>&1 && \
                rclone moveto "$(dest_path "$PWCHECK.partial")" "$(dest_path "$PWCHECK")" >/dev/null 2>&1
        else
            cp -- "$T" "$DEST/$PWCHECK.partial" 2>/dev/null && bm_place "$DEST/$PWCHECK.partial" "$DEST/$PWCHECK" 2>/dev/null
        fi
    fi
    rm -f "$T"
    return 0
}}
list_archives() {{
    if is_remote; then
        rclone lsf --files-only "$DEST" 2>/dev/null
    else
        ls -1 "$DEST" 2>/dev/null
    fi | {{ grep -E "$NAME_PATTERN" || true; }} | sort      # (none yet is an answer, not a failure)
}}
decompressor() {{
    case "${{1%.gpg}}" in
        *.zst) echo "zstd -dc" ;;
        *.gz|*.tgz) echo "gzip -dc" ;;
        *.xz) echo "xz -dc" ;;
        *.bz2) echo "bzip2 -dc" ;;
        *) echo "cat" ;;
    esac
}}
# (the password isn't kept in gpg's agent cache afterwards — a restore test right after must prove the password,
# not the cache; gpg 2.2.7+)
BM_GPG_NC=$(gpg --dump-options 2>/dev/null | grep -qx -- --no-symkey-cache && echo --no-symkey-cache)
encrypt_stream() {{
    if [[ "$ENCRYPT" == "1" ]]; then
        gpg --batch $BM_GPG_NC --yes --pinentry-mode loopback --passphrase-file "$PASS_FILE" --symmetric --cipher-algo AES256 -o -
    else
        cat
    fi
}}
decrypt_stream() {{
    if [[ "$1" == *.gpg ]]; then
        gpg --batch $BM_GPG_NC --yes --pinentry-mode loopback --passphrase-file "$PASS_FILE" -d
    else
        cat
    fi
}}
fetch_archive() {{
    if is_remote; then rclone cat "$(dest_path "$1")"; else cat "$(dest_path "$1")"; fi
}}
prune_current() {{
    local ALL N A BAD=0 ML NOTMINE STAMP DEL=()
    ML=$(made_list)
    # (only archives this computer made: two computers with a job of the same name in one place used to delete each
    # other's; archives from before this list existed are left alone too — said once)
    # (in the order they were MADE — the list's — not by the date in their names: after a day with a wrong clock every
    # new archive sorted as the oldest, and was deleted in the run that made it)
    # (…and one from before files went missing doesn't count, and stays: see bm_back_engine)
    mapfile -t ALL < <(grep -Fxf <(list_archives) "$ML" 2>/dev/null | grep -vxFf <(bm_kept_ids "$TARGET_NAME"))
    NOTMINE=$(list_archives | grep -cvFxf "$ML" 2>/dev/null)
    [[ -s "$ML" ]] || NOTMINE=$(list_archives | grep -c .)
    STAMP="$ML.said"
    if (( ${{NOTMINE:-0}} > 0 )) && [[ ! -e "$STAMP" ]]; then
        touch "$STAMP"
        log_line "NOTE: $NOTMINE archive(s) in $DEST weren't made by this computer's job (made before 2026.12.10.204, or by another computer with a job of the same name) - retention leaves them alone; delete them by hand once you don't need them."
        NOTES+=$'\n'"ℹ️ $TARGET_NAME: $NOTMINE older archive(s) there weren't made by this computer's job (made before this update, or by another computer using the same name) - they're never removed automatically; delete them by hand when you no longer need them."
    fi
    N=${{#ALL[@]}}
    if (( N > KEEP_LAST )); then
        for A in "${{ALL[@]:0:N-KEEP_LAST}}"; do
            log_line "Removing old archive $A from $DEST"
            # (a delete that fails — an expired login, a bucket that refuses deletes — is said, not hidden: the
            # destination would otherwise grow unnoticed until it's full)
            if is_remote; then rclone deletefile "$(dest_path "$A")" >>"$RUN_LOG" 2>&1 && DEL+=("$A") || BAD=1
            else rm -f "$(dest_path "$A")" && DEL+=("$A") || BAD=1; fi
        done
        # (only what was really deleted leaves the list — a listing that failed here must never empty it)
        if (( ${{#DEL[@]}} )); then
            # (grep: 1 = none left, fine; 2 = couldn't write it, a full disk: the old list stays. Swapped for the cut one,
            # what had fallen off it was never removed again)
            grep -vFxf <(printf '%s\n' "${{DEL[@]}}") "$ML" > "$ML.new" 2>/dev/null
            if (( $? < 2 )); then mv -f "$ML.new" "$ML" 2>/dev/null; else rm -f "$ML.new"; log_line "WARNING: couldn't write $ML (is its disk full?) - the old list is kept"; fi
        fi
    fi
    return $BAD
}}
clock_odd() {{ :; }}     # (tar: by the order they were made, never by date)
back_times() {{   # this computer's archives, by the date in their names
    local A D
    while IFS= LC_ALL=C read -r A; do
        D="${{A#"$PREFIX-"}}"
        printf '%s\\t%s\\n' "$(date -d "${{D:0:10}} ${{D:11:2}}:${{D:14:2}}:${{D:17:2}}" +%s 2>/dev/null)" "$A"
    done < <(grep -Fxf <(list_archives) "$(made_list)" 2>/dev/null)
}}
back_same() {{ false; }}  # (telling would mean reading both archives whole, from a cloud too: the one from before is always kept)
others_here() {{ :; }}   # (tar: retention only ever removes what THIS computer made — see made_list)
others_fix() {{ :; }}
made_list() {{   # this computer's own list of the archives it made in this destination (tar names don't say who)
    # (by the archives' name prefix: a renamed job keeps its old prefix — and with it, its list)
    echo "$LOG_DIR/.$PREFIX.made.$(printf '%s' "$DEST" | md5sum | cut -c1-12)"
}}
note_made() {{   # note_made NAME → on that list; a full disk: said (an archive that isn't on it is never removed)
    # Before the archive gets its name: cut off between the two, it was "another computer's" for ever and never removed. A name
    # on the list without its archive does nothing. Once only: retention counts the lines, and would remove one too many
    local ML; ML=$(made_list)
    grep -qxF -- "$1" "$ML" 2>/dev/null && return 0
    {{ [[ ! -s "$ML" || -z "$(tail -c 1 -- "$ML")" ]] || echo >> "$ML"; }} 2>/dev/null   # (a line cut off by a full disk: ended first)
    {{ echo "$1" >> "$ML"; }} 2>/dev/null && {{ bm_flush_one "$ML" file || log_line "NOTE: $ML isn't safely on the disk ($BM_FLUSH_WHY)"; return 0; }}
    log_line "WARNING: couldn't add $1 to $ML (is its disk full?) - retention won't remove that archive"
    NOTES+=$'\n'"⚠️ $TARGET_NAME: $1 couldn't be added to this computer's list of archives (is the disk with $LOG_DIR full?) - it will never be removed automatically: delete it by hand when you no longer need it."
}}
list_current() {{ list_archives; }}
restore_current() {{ fetch_archive "$1" | decrypt_stream "$1" | $(decompressor "$1") | tar -x -p{tar_extra} -C "$2"; }}
test_current() {{ ( set -o pipefail; fetch_archive "$1" | decrypt_stream "$1" | $(decompressor "$1") | tar -t | wc -l ); }}

# One folder: stored as <name>/... (as before). Several: stored by full path (home/you/Photos/...),
# so folders with the same name can't collide and a restore shows where each came from.
TAR_ARGS=()
if (( ${{#SOURCE_DIRS[@]}} == 1 )); then
    ONE="${{SOURCE_DIRS[0]%/}}"
    TAR_ARGS=(-C "$(dirname "$ONE")" --exclude="$(basename "$ONE")/.sync" --exclude="$(basename "$ONE")/{CRUMB_NAME}"{' --exclude="*.bm-backup"' if vm_overlay_excluded(job) else ''} --add-file="$(basename "$ONE")")
else
    TAR_ARGS=(-C /)
    for S in "${{SOURCE_DIRS[@]}}"; do R="${{S%/}}"; TAR_ARGS+=(--exclude="${{R#/}}/.sync" --exclude="${{R#/}}/{CRUMB_NAME}"); done
{'    TAR_ARGS+=(--exclude="*.bm-backup")   # (a VM live-backup overlay: it changes while being read)' if vm_overlay_excluded(job) else ''}
    for S in "${{SOURCE_DIRS[@]}}"; do R="${{S%/}}"; TAR_ARGS+=(--add-file="${{R#/}}"); done
fi
NETX=()
TAR_BASE=$([[ "${{TAR_ARGS[1]}}" == / ]] && echo "" || echo "${{TAR_ARGS[1]%/}}")
BM_SKIP_BASE="$TAR_BASE"   # (tar names what it couldn't read relative to this: the report gives full paths)
while IFS= LC_ALL=C read -r M; do R="${{M#"$TAR_BASE"}}"; NETX+=(--exclude="${{R#/}}"); done < <(net_mount_note)
# (this job's own archives, when they go inside a folder it backs up: each one held all the ones before it. Only they are
# left out — what else is in that folder is yours)
OWNX=()
while IFS= LC_ALL=C read -r M; do
    [[ -n "$M" ]] || continue
    [[ "${{BM_MODE:-}}" == --* ]] || log_line "Left out (this job's own archives): $M" >&2
    R="${{M#"$TAR_BASE"}}"; R=$(bm_literal "${{R#/}}")
    for P in "${{PREFIXES[@]}}"; do OWNX+=(--exclude="$R/$(bm_literal "$P")-[0-9][0-9][0-9][0-9]-[0-9][0-9]-[0-9][0-9]_*.t*"); done
done < <(bm_dests_inside "${{SOURCE_DIRS[@]}}")
# (anchored: from the top only — a folder of yours elsewhere with the same ending was left out too. --add-file and
# --no-unquote: a folder whose name starts with - or holds a backslash is that folder)
TAR_ARGS=("${{TAR_ARGS[@]:0:2}}" --exclude-caches --no-unquote --anchored --no-wildcards "${{NETX[@]}}" --wildcards "${{OWNX[@]}}" --no-anchored "${{TAR_ARGS[@]:2}}")

# The first destination gets the archive written straight there (no big local temp copy); every other
# destination gets a copy of that file — the folders are packed, compressed and encrypted only once.
STAMP=$(date +%Y-%m-%d_%H-%M-%S)
backup_current() {{
    local NAME TARGET TAR_ERR RCS TAR_RC PIPE_FAIL R
    local -a KEPT=(); local X
    for X in "${{TAR_ARGS[@]}}"; do
        for R in "${{SRC_SKIPPED[@]}}"; do R="${{R%/}}"; [[ "$X" == "--add-file=${{R#/}}" ]] && continue 2; done
        KEPT+=("$X")
    done
    TAR_ARGS=("${{KEPT[@]}}")
    for X in "${{TAR_ARGS[@]}}"; do
        if [[ "$X" == --add-file= ]]; then     # (/ itself has no name for tar: the archive was empty, and "made")
            log_line "ERROR: a tar job can't back up / itself - choose the folders in it (/etc, /home, ...) in the job's settings"
            return 1
        fi
    done
    umask 077   # (archives hold copies of private files — ~/.ssh, .env: readable by you only, like restic's and borg's)
    NAME="$PREFIX-$STAMP$EXT"
    TARGET=$(dest_path "$NAME")
    # (two runs within one second: never over the archive the first one made)
    while ! is_remote && [[ -e "$TARGET" ]]; do
        sleep 1; NAME="$PREFIX-$(date +%Y-%m-%d_%H-%M-%S)$EXT"; TARGET=$(dest_path "$NAME")
    done
    # a half-written archive left by a run that was cut off (this job holds its lock: no run of it is writing now)
    # (only the one THIS computer left: another computer with a job of this name may be writing its own right now —
    # it was deleted under it, and that backup failed. Its name is noted before it's written)
    # (the note is on the disk before the archive is begun: a power cut took it along, and the half one stayed for good)
    local HALF HL LEFT="" HRC
    HL="$(made_list).partial"
    while IFS= LC_ALL=C read -r HALF; do
        [[ "$HALF" == "$PREFIX"-[0-9][0-9][0-9][0-9]-*.partial && "$HALF" != */* ]] || continue
        if is_remote; then rclone deletefile "$(dest_path "$HALF")" >/dev/null 2>&1; HRC=$?; (( HRC == 3 || HRC == 4 )) && HRC=0      # (3, 4: it isn't there)
        else rm -f -- "$(dest_path "$HALF")"; HRC=$?; fi
        (( HRC == 0 )) || LEFT+="$HALF"$'\n'      # (couldn't be removed now: the next run tries again)
    done < <(cat -- "$HL" 2>/dev/null)
    printf '%s%s\n' "$LEFT" "$NAME.partial" > "$HL" 2>/dev/null
    bm_flush_one "$HL" file && bm_flush_one "$LOG_DIR" file || log_line "NOTE: $HL isn't safely on the disk ($BM_FLUSH_WHY) - after a power cut now, a half archive would stay in $DEST"
    if ! is_remote; then      # (from before that, or another computer's: which, nobody can tell)
        while IFS= LC_ALL=C read -r HALF; do
            log_line "NOTE: $HALF is the half of an archive that was cut off - if no other computer is writing it, delete it by hand"
        done < <(find "$DEST/" -maxdepth 1 -type f -name "$(bm_literal "$PREFIX")-[0-9][0-9][0-9][0-9]-*.partial" ! -name "*.pwcheck.*" -mtime +1 2>/dev/null)
    fi
    if [[ -n "$BUILT_TARGET" ]]; then
        log_line "Copying the archive made for the first destination → $TARGET"
        if [[ "$BUILT_TARGET" == /* ]] && ! is_remote; then
            BM_FLUSH_WHY=""; cp -- "$BUILT_TARGET" "$TARGET.partial" 2>>"$RUN_LOG" && {{ note_made "$NAME"; BM_FLUSH_WHY=""; bm_place "$TARGET.partial" "$TARGET"; }} && {{ BACKUP_NOTE="copied $NAME"; return 0; }}
        elif command -v rclone >/dev/null 2>&1; then
            # (--timeout: how long the server may take to answer after the upload — one archive holds everything)
            rclone copyto --timeout=30m "$BUILT_TARGET" "$TARGET.partial" >>"$RUN_LOG" 2>&1 && note_made "$NAME" && \
                rclone moveto --timeout=30m "$TARGET.partial" "$TARGET" >>"$RUN_LOG" 2>&1 && {{ BACKUP_NOTE="copied $NAME"; return 0; }}
        fi
        [[ "$BUILT_TARGET" == /* ]] && ! is_remote && [[ -n "$BM_FLUSH_WHY" ]] && log_line "$BM_FLUSH_WHY"
        log_line "Copying failed — making the archive for $DEST from the folders instead."
    fi
    TAR_ERR=$(mktemp)
    # (tar's messages in English, its file names as they are: what it left out is read from those words — in German every run was "✅")
    if is_remote; then
        LANGUAGE= LC_ALL=C.UTF-8 tar --ignore-failed-read{tar_extra} "${{EXCLUDE_LINES[@]}}" -cf - "${{TAR_ARGS[@]}}" 2>"$TAR_ERR" \\
            | $COMPRESS_CMD | encrypt_stream | rclone rcat --timeout=30m "$TARGET.partial" 2>>"$RUN_LOG"
        RCS=("${{PIPESTATUS[@]}}")
    else
        # (the writing side's errors — a read-only or full disk — in the run's log: the reason shown, not a bare "failed")
        LANGUAGE= LC_ALL=C.UTF-8 tar --ignore-failed-read{tar_extra} "${{EXCLUDE_LINES[@]}}" -cf - "${{TAR_ARGS[@]}}" 2>"$TAR_ERR" \\
            | {{ $COMPRESS_CMD; }} 2>>"$RUN_LOG" | {{ encrypt_stream > "$TARGET.partial"; }} 2>>"$RUN_LOG"
        RCS=("${{PIPESTATUS[@]}}")
    fi
    # (a folder itself that tar couldn't find: with --ignore-failed-read that's an empty archive and "fine")
    local GONE="" NOTHERE=0 A
    for A in "${{TAR_ARGS[@]}}"; do
        [[ "$A" == --add-file=* ]] && grep -qF -- "tar: ${{A#--add-file=}}: Warning: Cannot stat" "$TAR_ERR" && {{ GONE="${{A#--add-file=}}"; NOTHERE=1; }}
    done
    cat "$TAR_ERR" >> "$RUN_LOG"; rm -f "$TAR_ERR"   # (unreadable files: named after the run, like restic / borg)
    TAR_RC=${{RCS[0]}}
    PIPE_FAIL=0
    for R in "${{RCS[@]:1}}"; do (( R != 0 )) && PIPE_FAIL=1; done
    if (( NOTHERE )); then
        log_line "ERROR: $TAR_BASE/$GONE couldn't be opened - no archive kept"
        if is_remote; then rclone deletefile "$TARGET.partial" >/dev/null 2>&1; else rm -f -- "$TARGET.partial"; fi
        return 1
    fi
    # GNU tar: 1 = some files changed while being archived (archive still usable), 2 = fatal
    if (( TAR_RC > 1 || PIPE_FAIL )); then
        if [[ " ${{RCS[*]}} " == *" 143 "* || " ${{RCS[*]}} " == *" 137 "* ]]; then   # (stopped: the watchdog said why, just above)
            log_line "ERROR: the archive couldn't be made: a step was stopped (tar exit $TAR_RC, the rest: ${{RCS[*]:1}}) — see the line above"
        elif [[ " ${{RCS[*]}} " == *" 127 "* ]]; then      # (a program that isn't there: "is the disk full?" sent people looking in the wrong place)
            local P MISS=""
            for P in tar "${{COMPRESS_CMD%% *}}" $([[ "$ENCRYPT" == 1 ]] && echo gpg) $(is_remote && echo rclone); do command -v "$P" >/dev/null 2>&1 || MISS+="${{MISS:+, }}$P"; done
            log_line "ERROR: the archive couldn't be made: ${{MISS:-a program it needs}} isn't installed here - install it, or choose another compression in the job's settings"
        else
            log_line "ERROR: the archive couldn't be made (tar exit $TAR_RC, the rest: ${{RCS[*]:1}}) — is the destination full or read-only?"
        fi
        if is_remote; then rclone deletefile "$TARGET.partial" >/dev/null 2>&1; else rm -f "$TARGET.partial"; fi
        return 1
    fi
    # finished: only now under its real name (a run cut off midway leaves a .partial, never a short archive that
    # counts as a kept one — and pushes a good older one out); on disk for real before the rename (a power cut)
    note_made "$NAME"; BM_FLUSH_WHY=""   # (one this computer made: the only kind its retention removes)
    if is_remote; then
        rclone moveto --timeout=30m "$TARGET.partial" "$TARGET" >>"$RUN_LOG" 2>&1 || {{ log_line "couldn't rename $TARGET.partial"; return 1; }}
    else
        # (a disk that fills up at the last moment, or refuses it: never "created" for an archive that isn't there, and no old one goes for it)
        bm_place "$TARGET.partial" "$TARGET" 2>>"$RUN_LOG" || {{ log_line "ERROR: the archive isn't safely on the disk: $BM_FLUSH_WHY"; rm -f -- "$TARGET.partial"; return 1; }}
    fi
    [[ -z "$BUILT_TARGET" ]] && BUILT_TARGET="$TARGET"
    BACKUP_NOTE="created $NAME"
    (( TAR_RC == 1 )) && BACKUP_NOTE="$BACKUP_NOTE ⚠️ (some files changed while archiving)"
    return 0
}}
""" + _engine_driver("Tar", "archives")


def kopia_make_local_folders(job: dict, only: list[str] | set[str] | None = None) -> list[str]:
    """Kopia makes a repository only in a folder that's there: a new local one (main or extra destination — round 6:
    extras added under 🗂️ Destinations failed every run) is made when the job is saved, while you're here — never by
    its runs, where a missing folder means an unplugged disk and must stay an error. Only inside a folder that exists,
    and not in an empty, unmounted folder where disks are usually mounted (a disk that isn't plugged in).
    `only`: the destinations NEW in this save — called where you add them, never when the job's files are written again
    (round 7: a rewrite with the disk unplugged made the folder on the internal disk, and the next run a new repository
    there). One that couldn't be made (the disk wasn't in) is marked, and tried again at your next save — without the
    mark saving again did nothing, and every run failed. Returns those, to be said."""
    missing: list[str] = []
    if job.get("engine") != "kopia":
        return missing
    todo = set(job.pop("kopia_folders_todo", None) or [])   # (on the job: the main destination's entry is made anew)
    for r in restic_repos(job):
        repo = str(r.get("repo") or "")
        if only is not None and repo not in only and repo not in todo:
            continue
        if r.get("import_existing") or not repo.startswith("/") or os.path.exists(repo):
            continue
        par = os.path.dirname(repo)
        try:
            if not os.path.isdir(par) or drive_looks_away(par):
                raise OSError
            os.mkdir(repo, 0o700)
        except OSError:
            missing.append(repo)
    if missing:
        job["kopia_folders_todo"] = missing
    return missing


def kopia_folder_note(missing: list[str]) -> str:
    """What to say when a Kopia destination's folder couldn't be made ("" when all were)."""
    return (f" ⚠️ Couldn't make the folder {', '.join(missing)} (is its disk plugged in?) — its backups fail until it's "
            "there: plug the disk in and save the job again.") if missing else ""


def generate_engine_backup_files(job: dict, state: dict) -> tuple[bool, str]:
    """Every file the job needs, written. A file that can't be written (a full disk, a folder that isn't writable) is (False, why) — never an
    error that ends whatever called it (a queue of runs, a timer switched on: r2-app-b-8)."""
    try:
        return _write_engine_backup_files(job, state)
    except OSError as e:
        return False, f"its files couldn't be written: {e.strerror or e}" + (f" ({e.filename})" if getattr(e, "filename", None) else "")


def _write_engine_backup_files(job: dict, state: dict) -> tuple[bool, str]:
    engine = job["engine"]
    slug = job["name"]
    SCRIPTS_DIR.mkdir(parents=True, exist_ok=True)
    log_dir = backup_logs_dir(engine)
    log_dir.mkdir(parents=True, exist_ok=True)
    unit_base = backup_unit_base(engine, slug)
    bad = engine_names_problem(job)
    if bad:
        return False, bad
    helpers = job_list_texts(state, engine, job)
    need = [engine]
    if engine == "tar":
        need += [TAR_COMPRESSION.get(job.get("compression", "zstd"), TAR_COMPRESSION["zstd"])[2], "gpg" if job.get("encrypt") else None]
    elif any(str(r["repo"]).startswith("rclone:") for r in restic_repos(job)):
        need.append("rclone")
    lists = engine_lists_bash(engine, slug, tuple(t for t in need if t))
    # (SRC_EMPTY_SKIP: read from its .emptyskip file at the top; Borg's and tar's prune list is always the same)
    empty_skip = "" if "emptyprune" in helpers else "SRC_EMPTY_PRUNE=(" + " ".join(shlex.quote(a) for a in src_empty_skip_args(job, engine)[1]) + ")"
    body = empty_skip + f"\nAWAY_DAYS={adv_value(job, 'away_days')}   # a folder is away or empty: old backups stay " \
        "until it's back (0), for this many days, or are cleaned up all the same (-1)\n" + \
        {"borg": _borg_script_body, "kopia": _kopia_script_body, "tar": _tar_script_body}[engine](job)
    label = BACKUP_ENGINES[engine]["label"]
    script = _backup_script_preamble(
        label, slug, unit_base, job_webhook_bash(state, job), log_dir, lists, job_extras(state, job), f"{engine}-{slug}",
        job.get("alert_repeat", "hourly")
    ) + crumb_bash(engine, job, dsts_read="crumbdests" in helpers) + body
    script_path = backup_script_path(engine, slug)
    ok, err = write_job_files(script_path, script, helpers)     # (its lists first: a run never finds a new script without its lists)
    if not ok:
        return False, f"its files couldn't be written: {err}"
    script_path.chmod(0o700)      # (holds no secrets itself, but reads the password file)
    check_script_again(job["engine"], job, state)
    return _write_user_backup_units(
        unit_base, f"{label} Backup ({slug})", script_path,
        job.get("schedule", "manual"), bool(job.get("timer_enabled", True)),
    )


def format_kopia_listing(raw: str) -> tuple[str, str]:
    try:
        items = json.loads(raw)
    except json.JSONDecodeError:
        return raw, ""
    lines = []
    newest = ""
    for it in sorted(items, key=lambda x: x.get("startTime", "")):
        obj = (it.get("rootEntry") or {}).get("obj", "?")
        src = it.get("source") or {}
        size = ((it.get("rootEntry") or {}).get("summ") or {}).get("size")
        size_s = _format_bytes(float(size)) if isinstance(size, (int, float)) else "-"
        lines.append(f"{obj}  {local_stamp(it.get('startTime', ''))[:19]}  {src.get('userName', '')}@{src.get('host', '')}:{src.get('path', '')}  {size_s}")
        newest = obj
    return "\n".join(lines) or "No snapshots in this repository yet.", newest


def format_restore_listing(kind: str, raw: str, job: dict | None = None, repo_index: int = 1) -> tuple[str, str]:
    """(everything in the repository, the restore point offered: the newest of THIS job — several jobs can share one
    repository, and its newest was then another job's). None of this job's there (imported): the newest of all."""
    if kind == "restic":
        return raw or "No snapshots found.", "latest"      # (the script's "latest": this job's)
    if kind == "kopia":
        listing, newest = format_kopia_listing(raw)
        srcs = {s.rstrip("/") for s in job_sources(job)} if job else set()
        with contextlib.suppress(ValueError, AttributeError, TypeError):
            mine = [x for x in json.loads(raw[raw.index("["):]) if (x.get("source") or {}).get("path", "").rstrip("/") in srcs]
            if mine:
                newest = (max(mine, key=lambda x: x.get("startTime", "")).get("rootEntry") or {}).get("obj") or newest
        return listing, newest
    lines = [ln for ln in raw.splitlines() if ln.strip()]
    if not lines:
        return "Nothing found.", ""
    if kind == "borg" and job:
        repos = restic_repos(job)
        pre = (repos[repo_index - 1].get("tag") if 0 < repo_index <= len(repos) else "") or job["name"]
        lines = [ln for ln in lines if re.match(re.escape(pre) + r"-\d{4}-\d\d-\d\dT", ln)] or lines
    default = lines[-1].split()[0] if kind == "borg" else lines[-1].strip()
    return raw, default


# --- EXISTING-REPOSITORY CHECK (run before saving a job) ---
# Without a password a probe still learns whether a repository is there: it tries a dummy
# password, and "wrong password" then means "something exists here".
PROBE_DUMMY_PASSWORD = "backupmanager-probe-not-the-real-password"
PROBE_TIMEOUT = 90


def read_password_file(path: str) -> str | None:
    p = Path(os.path.expanduser(path)) if path else None
    if not p or not p.is_file():
        return None
    try:
        lines = p.read_text(errors="replace").splitlines()
    except OSError:
        return None
    return lines[0].rstrip("\r") if lines else ""


def _probe_run(cmd: list[str], env: dict, data: bytes | None = None) -> tuple[int, str]:
    try:
        res = subprocess.run(      # (in English: "bad session key" is looked for in its answer)
            cmd, env={**env, "LC_ALL": "C", "LANGUAGE": ""}, input=data, stdin=None if data is not None else subprocess.DEVNULL,
            capture_output=True, timeout=PROBE_TIMEOUT,
        )
    except subprocess.TimeoutExpired:
        return -1, "timed out"
    except OSError as e:
        return -1, str(e)
    out = (res.stderr or b"").decode("utf-8", "replace") + (res.stdout or b"").decode("utf-8", "replace")
    return res.returncode, out


def _last_line(text: str) -> str:
    lines = [ln.strip() for ln in text.splitlines() if ln.strip()]
    return lines[-1][:200] if lines else "unknown error"


def probe_repository(kind: str, repo: str, password: str | None, encrypt: bool = False, prefix: str = "") -> tuple[str, str]:
    """Look at a backup location before a job is saved (_probe_repository says what comes back). One you may not read
    is an answer too ("error"): it ended the app, and the password was in what that printed."""
    try:
        return _probe_repository(kind, repo, password, encrypt, prefix)
    except OSError as e:
        return "error", f"You can't read {e.filename or repo} ({e.strerror or type(e).__name__})"


def _probe_repository(kind: str, repo: str, password: str | None, encrypt: bool, prefix: str) -> tuple[str, str]:
    """`prefix`: what this job's archives are called (tar) — several jobs may keep theirs in one folder, each with a
    password of its own, so only this job's are tried.

    Returns (state, detail) where state is one of:
      ok       repository exists and the password unlocks it
      exists   repository exists (no password was available to test)
      badpass  repository exists and the password is wrong
      missing  nothing there yet (a new repository will be created)
      error    couldn't tell (unreachable, tool error) — detail says why
      skipped  nothing to check (tool not installed, unencrypted tar)
    """
    pw = password if password else PROBE_DUMMY_PASSWORD
    tested = bool(password)

    if kind == "restic":
        if not shutil.which("restic"):
            return "skipped", "restic is not installed"
        env = {k: v for k, v in os.environ.items() if k not in ("RESTIC_PASSWORD_FILE", "RESTIC_PASSWORD_COMMAND")}
        env.update(RESTIC_REPOSITORY=repo, RESTIC_PASSWORD=pw)
        rc, out = _probe_run(["restic", "cat", "config"], env)
        low = out.lower()
        if rc == 0:
            return "ok", ""
        # (restic asks "Is there a repository…" after every failure: a server that's off isn't "nothing there" — the job
        # was saved as a new one, with a made-up password)
        if rc != 10 and re.search(r"dial tcp|connection (refused|reset|timed out)|no such host|network is unreachable|i/o timeout|"
                                  r"context deadline|no route to host|x509|unauthorized|access ?denied|permission denied|"
                                  r"could not resolve|connection closed|kex_exchange|host key verification failed|not found in known_hosts|unexpected eof|unable to start the sftp", low):
            return "error", next((ln.strip()[:200] for ln in out.splitlines() if ln.strip()), "unknown error")
        if rc == 10 or "does not exist" in low or "is there a repository" in low:
            return "missing", ""
        if rc == 12 or "wrong password" in low or "no key found" in low:
            return ("badpass" if tested else "exists"), ""
        return "error", _last_line(out)

    if kind == "borg":
        if not shutil.which("borg"):
            return "skipped", "borg is not installed"
        env = {k: v for k, v in os.environ.items() if k not in ("BORG_PASSCOMMAND", "BORG_PASSPHRASE_FD")}
        env.update(
            BORG_PASSPHRASE=pw,
            BORG_RSH="ssh -o BatchMode=yes",
            BORG_RELOCATED_REPO_ACCESS_IS_OK="yes",
            BORG_UNKNOWN_UNENCRYPTED_REPO_ACCESS_IS_OK="yes",
            BORG_DISPLAY_PASSPHRASE="no",
        )
        rc, out = _probe_run(["borg", "info", repo], env)
        low = out.lower()
        if rc == 0:
            return "ok", ""
        if "does not exist" in low:
            return "missing", ""
        if "incorrect" in low and "passphrase" in low:
            return ("badpass" if tested else "exists"), ""
        return "error", _last_line(out)

    if kind == "kopia":
        if not shutil.which("kopia"):
            return "skipped", "kopia is not installed"
        if repo.startswith("rclone:"):
            args = ["rclone", f"--remote-path={repo[len('rclone:'):]}"]
        else:
            try:     # (os.stat, not exists(): that says "no" for a folder you may not look into)
                os.stat(os.path.expanduser(repo))
            except FileNotFoundError:
                return "missing", ""
            args = ["filesystem", f"--path={os.path.expanduser(repo)}"]
        with tempfile.TemporaryDirectory(prefix="backupmanager-kopia-probe-") as td:
            cfg = os.path.join(td, "probe.config")
            env = dict(os.environ, KOPIA_PASSWORD=pw, KOPIA_CHECK_FOR_UPDATES="false")
            rc, out = _probe_run(
                ["kopia", "repository", "connect", *args, "--config-file", cfg,
                 "--cache-directory", os.path.join(td, "cache")], env,
            )
            if rc == 0:
                _probe_run(["kopia", "repository", "disconnect", "--config-file", cfg], env)
                return "ok", ""
        low = out.lower()
        if "not initialized" in low:
            return "missing", ""
        if "password" in low and ("invalid" in low or "incorrect" in low):
            return ("badpass" if tested else "exists"), ""
        return "error", _last_line(out)

    if kind == "tar":
        if not encrypt:
            return "skipped", ""
        if is_rclone_remote(repo):
            if not shutil.which("rclone"):
                return "skipped", "rclone is not installed"
            rc, out = _probe_run(["rclone", "lsf", "--files-only", repo], dict(os.environ))
            if rc != 0:
                low = out.lower()
                return ("missing", "") if "not found" in low else ("error", _last_line(out))
            names = out.splitlines()
        else:
            try:
                names = os.listdir(os.path.expanduser(repo))
            except FileNotFoundError:
                names = []
        encrypted = sorted(n.strip() for n in names if re.search(r"\.tar(\.[a-z0-9]+)?\.gpg$", n.strip()))
        others, check = [], ""
        if prefix:
            mine = re.compile(re.escape(prefix) + r"-\d{4}-\d\d-\d\d_")
            others = [n for n in encrypted if not mine.match(n)]
            encrypted = [n for n in encrypted if mine.match(n)]
            check = next((n.strip() for n in names if n.strip() == f"{prefix}.pwcheck.gpg"), "")     # (what its runs go by)
        if not encrypted and not check:
            return "missing", (f"there are {len(others)} encrypted archive(s) there, but none named {prefix}-… "
                               f"(the newest one: {others[-1]})" if others else "")
        if not tested:
            return "exists", f"{len(encrypted)} encrypted archive(s)"
        if not shutil.which("gpg"):
            return "skipped", "gpg is not installed, so the password couldn't be tested"
        newest = check or encrypted[-1]
        if is_rclone_remote(repo):
            try:
                head = subprocess.run(["rclone", "cat", "--head", "65536", join_location(repo, newest)],
                                      capture_output=True, timeout=PROBE_TIMEOUT).stdout
            except Exception as e:
                return "error", str(e)
        else:
            with open(Path(os.path.expanduser(repo)) / newest, "rb") as fh:
                head = fh.read(65536)
        if not head:
            return "error", f"couldn't read {newest} there"
        with tempfile.NamedTemporaryFile("w", delete=False) as pf:
            pf.write(pw)
            pass_path = pf.name
        try:
            os.chmod(pass_path, 0o600)
            # Only the start of the archive is fed in: a wrong passphrase fails immediately with
            # "bad session key"; the right one gets past that and then just hits the truncation.
            _, out = _probe_run(["gpg", "--batch", "--no-symkey-cache", "--pinentry-mode", "loopback",
                                 "--passphrase-file", pass_path, "-d", "-o", "/dev/null"], dict(os.environ), head)
        finally:
            os.unlink(pass_path)
        low = out.lower()
        if "bad session key" in low or "bad passphrase" in low:
            return "badpass", ""
        return "ok", ""

    return "skipped", ""


