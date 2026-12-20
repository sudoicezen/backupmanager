# =========================================================================================
# --- 🏠 YOUR OWN BACKUP SERVER (rest-server), PROXMOX BACKUP SERVER, BACKUP PROVIDERS ---
# =========================================================================================
REST_SERVER_VERSION = "0.14.0"
# (its release's own SHA256SUMS, checked against GitHub's digests 2026-12-15: a download is installed as root only
# when it matches — raise them together with the version)
REST_SERVER_SHA256 = {"amd64": "4c9c95bc079a0334e81fad379b19dc5c3353c71c2c88d652cafce2081c2b1c66",
                      "arm64": "cef139cbe8b27b16bda731d17f093b0aa466b8c60b136c12d78b6f2bff3daf22",
                      "armv7": "1b01b6a98b59d68ae8cf472189a92c2c17d0a49f8a3542fc986ea7a921e55742"}
SERVER_SECRETS_DIR = CONFIG_DIR / "secrets"


def rest_server_setup_sh(user: str, data: str, port: int, append_only: bool, loosen: bool = False,
                         relogin: bool = False) -> str:
    """Runs (as root, once) on the server: installs rest-server, a login for `user`, and a systemd service.
    The password comes from the file next to the script (deleted afterwards), never the command line."""
    q = shlex.quote
    return f"""#!/usr/bin/env bash
# backupmanager: set up restic's rest-server here — {'APPEND-ONLY (backups can be added, never deleted)' if append_only else 'normal mode'}
set -euo pipefail
HERE="$(cd "$(dirname "$0")" && pwd)"
U={q(user)}; DATA={q(data)}; PORT={int(port)}
if ! command -v rest-server >/dev/null 2>&1; then
    if command -v apt-get >/dev/null && apt-get install -y restic-rest-server >/dev/null 2>&1; then
        systemctl disable --now restic-rest-server >/dev/null 2>&1 || true   # we run our own service below
    else
        case "$(uname -m)" in
            x86_64) A=amd64; S={REST_SERVER_SHA256["amd64"]} ;;
            aarch64) A=arm64; S={REST_SERVER_SHA256["arm64"]} ;;
            armv7l) A=armv7; S={REST_SERVER_SHA256["armv7"]} ;;
            *) echo "No rest-server download for this kind of computer ($(uname -m)) — install rest-server yourself, then run this again."; exit 1 ;;
        esac
        T=$(mktemp -d)
        curl -fsSL -o "$T/rs.tar.gz" "https://github.com/restic/rest-server/releases/download/v{REST_SERVER_VERSION}/rest-server_{REST_SERVER_VERSION}_linux_$A.tar.gz"
        # (installed as root only if it's exactly the published release)
        echo "$S  $T/rs.tar.gz" | sha256sum -c - >/dev/null || {{ echo "The rest-server download doesn't match its published checksum — nothing was installed."; rm -rf "$T"; exit 1; }}
        tar -xzf "$T/rs.tar.gz" -C "$T"
        install -m 755 "$(find "$T" -type f -name rest-server | head -1)" /usr/local/bin/rest-server
    fi
fi
if ! command -v htpasswd >/dev/null 2>&1; then
    apt-get install -y apache2-utils >/dev/null 2>&1 || dnf install -y httpd-tools >/dev/null 2>&1 || \\
        pacman -S --noconfirm apache >/dev/null 2>&1 || zypper -n install apache2-utils >/dev/null 2>&1 || true
fi
command -v htpasswd >/dev/null || {{ echo "htpasswd (apache2-utils / httpd-tools) is needed — install it and run again."; exit 1; }}
# (a folder that's in use already stays as it is: taken over whole, every other user and service lost it — /home even locked
# everybody out. The backups then go into a folder of their own inside it)
if [ -d "$DATA" ] && [ ! -f "$DATA/.htpasswd" ] && [ -n "$(ls -A "$DATA" 2>/dev/null)" ]; then
    DATA="${{DATA%/}}/restic-rest-server"
    echo "That folder is in use: the backups go into $DATA, a folder of their own inside it."
fi
# (one server for every computer that backs up here: a second setup never takes another folder or "append-only" away from the rest)
UNIT=/etc/systemd/system/backupmanager-rest-server.service
if [ -f "$UNIT" ]; then
    OLD=$(sed -n 's/^ExecStart=.* --path \\([^ ]*\\) .*/\\1/p' "$UNIT")
    if [ -n "$OLD" ] && [ "$OLD" != "${{DATA%/}}" ]; then
        echo "This server already keeps its backups in $OLD: use that folder here too. Nothing was changed."; exit 1
    fi
    OLDP=$(sed -n 's/^ExecStart=.* --listen :\\([0-9]*\\).*/\\1/p' "$UNIT")
    if [ -n "$OLDP" ] && [ "$OLDP" != "$PORT" ]; then
        echo "This server already answers on port $OLDP, for every computer that uses it: use that one here too. Nothing was changed."; exit 1
    fi
    if grep -q -- '--append-only' "$UNIT"; then NOWAO=1; else NOWAO=0; fi
    if [ "$NOWAO" != {'1' if append_only else '0'} ] && [ {'1' if loosen else '0'} = 0 ]; then
        echo "Append-only is $([ "$NOWAO" = 1 ] && echo on || echo off) on this server, for every computer that uses it. Set it the same here, or tick that you want to change it for all. Nothing was changed."; exit 1
    fi
fi
if [ -f "$DATA/.htpasswd" ] && grep -q "^$U:" "$DATA/.htpasswd" && [ {'1' if relogin else '0'} = 0 ]; then
    echo "The login $U exists already on this server - another computer's? A new password would lock it out. Choose another name, or tick that it's yours. Nothing was changed."; exit 1
fi
id restic-rest >/dev/null 2>&1 || useradd -r -s /usr/sbin/nologin -d "$DATA" restic-rest
mkdir -p "$DATA"; chown restic-rest: "$DATA"; chmod 700 "$DATA"
touch "$DATA/.htpasswd"
htpasswd -B -i "$DATA/.htpasswd" "$U" < "$HERE/pw"
chown restic-rest: "$DATA/.htpasswd"; chmod 600 "$DATA/.htpasswd"
cat > /etc/systemd/system/backupmanager-rest-server.service <<EOF
[Unit]
Description=restic rest-server (set up by backupmanager){' — append-only' if append_only else ''}
After=network-online.target

[Service]
User=restic-rest
ExecStart=$(command -v rest-server) --path $DATA --listen :$PORT --private-repos{' --append-only' if append_only else ''}
Restart=on-failure
NoNewPrivileges=true
ProtectSystem=strict
ReadWritePaths=$DATA

[Install]
WantedBy=multi-user.target
EOF
systemctl daemon-reload
systemctl enable backupmanager-rest-server >/dev/null
# (on the disk: after a power cut an empty unit never starts, and an empty login file lets nobody in)
sync -f /etc/systemd/system /usr/local/bin "$DATA" || sync
systemctl restart backupmanager-rest-server
sleep 1
systemctl is-active --quiet backupmanager-rest-server && echo "✅ rest-server runs on port $PORT (data in $DATA)" || \\
    {{ journalctl -u backupmanager-rest-server -n 20 --no-pager; exit 1; }}
"""


def rest_server_env_text(user: str, pw: str, host: str, port: int, sub: str = "") -> str:
    return (f"# Login for your rest-server on {host} (written by backupmanager). Private: chmod 600.\n"
            f"RESTIC_REPOSITORY={shlex.quote(f'rest:http://{user}:{pw}@{host}:{port}/{user}/{sub}')}\n")


def write_rest_env(path: Path, user: str, pw: str, host: str, port: int, sub: str = "") -> None:
    put_file(path, rest_server_env_text(user, pw, host, port, sub))


def write_rest_envs(state: dict, path: Path, user: str, pw: str, host: str, port: int) -> None:
    """The login file of a rest-server user, and those of the jobs with a folder of their own under that login (each
    names its own address): a new password goes into all of them."""
    write_rest_env(path, user, pw, host, port)
    base = f"rest:http://{host}:{port}/{user}/"
    for job in state.get("restic_jobs", []):
        for r in restic_repos(job):
            sub, env = (r.get("repo") or "").removeprefix(base), r.get("env_file")
            if sub and sub != r.get("repo") and env and Path(env).parent == path.parent and Path(env) != path:
                write_rest_env(Path(env), user, pw, host, port, sub)


def place_users(state: dict, job: dict, repo: str) -> tuple[bool, str]:
    """Who backs up to this address already: (this job does, the name of another job that has it with ANOTHER password —
    this one could never open that repository; with the same password file, sharing works)."""
    key, pw = repo_key(repo), os.path.expanduser(job.get("password_file") or "")
    had = any(repo_key(r.get("repo", "")) == key for r in restic_repos(job))
    for j in [*state.get("restic_jobs", []), *state.get("backup_jobs", [])]:
        for r in restic_repos(j) if j is not job else []:
            if repo_key(r.get("repo", "")) == key and os.path.expanduser(r.get("password_file") or "") != pw:
                return had, str(j.get("name"))
    return had, ""


def own_place(state: dict, job: dict, make) -> tuple[str, str, bool]:
    """A folder of its own for a job on a server whose usual one is another job's: (folder name, address — make(name) —,
    the job backs up there already). job-…: a plain "data" or "keys" is refused by rest-server."""
    stem = "job-" + re.sub(r"[^A-Za-z0-9_.-]", "_", str(job.get("name") or "x"))
    n = 1
    while True:      # (a renamed job may have the name already)
        name = stem if n == 1 else f"{stem}-{n}"
        had, taken = place_users(state, job, make(name))
        if had or not taken:
            return name, make(name), had
        n += 1


# --- Proxmox Backup Server (file-level backups with proxmox-backup-client) ---
def pbs_unit_base(job: dict) -> str:
    return f"backupmanager-pbs-{re.sub(r'[^A-Za-z0-9_.-]', '_', job['name'])}"


def pbs_own_id(jobs: list[dict], job: dict) -> str:
    """The name a job's backups are filed under, "" = the computer's. The server keeps its "last 7 days…" per name: two jobs
    of one computer in one place shared it, and each one's clean-up removed the other's backups. The first keeps the
    computer's name (its history stays); every later one gets its own."""
    place = lambda j: (j.get("repository"), j.get("namespace") or "")  # noqa: E731
    for j in jobs:
        if j is job:
            return ""
        if place(j) == place(job):
            return re.sub(r"[^A-Za-z0-9_.-]", "_", str(job.get("name") or "job"))
    return ""


def pbs_ok_file(job: dict) -> Path:
    return CONFIG_DIR / "pbs-ok" / pbs_unit_base(job)


def pbs_script(job: dict) -> str:
    q = shlex.quote
    py = app_python()
    names: list[str] = []
    for p in job["sources"]:      # (two folders of the same name, /a/Photos and /b/Photos, need two archive names)
        base = n = re.sub(r"[^A-Za-z0-9_-]", "_", Path(p).name or "root")
        while n in names:
            n = f"{base}-{int(n.rsplit('-', 1)[-1]) + 1 if re.fullmatch(re.escape(base) + r'-[0-9]+', n) else 2}"
        names.append(n)
    archives = " ".join(q(f"{n}.pxar:{p}") for n, p in zip(names, job["sources"]))
    k = job.get("keep", {})
    keep = " ".join(f"--keep-{n} {int(k[n])}" for n in ("daily", "weekly", "monthly") if k.get(n))
    notes = str(pbs_ok_file(job))
    # (written here, not inside the text below: Python before 3.12 takes no # there)
    skip_alert = alert_call_bash('"📂 PBS backup ' + _bash_dq(job['name']) + ': ${#AWAY[@]} folder(s) skipped on $(uname -n)" '
                                 '15105570 "$WITHOUT" "Proxmox Backup Server" ' + q(job['name']), "BM_DISCORD=1 ")
    thin_if = ('if (( AWAY_HOLD || EMPTY == ${#SRCS[@]} )); then echo "NOT thinned: a folder is empty or not there, so the old backups '
               'may hold its last good copies"\n'
               'elif (( $(head -n 1 "$BACKHELD" 2>/dev/null || echo 0) > BM_T0 )); then echo "NOT thinned: a folder came back with fewer '
               'files than it had, so old backups stay until $(date -d "@$(head -n 1 "$BACKHELD")" +%F). All as it should be? rm \'$BACKHELD\'"\n'
               'else') if keep else ""
    return f"""#!/usr/bin/env bash
# backupmanager: Proxmox Backup Server job '{job['name']}' — plain script, works without backupmanager.
set -uo pipefail
export PBS_REPOSITORY={q(job['repository'])}
BACKUP_ID="$(uname -n)"{q('-' + job['backup_id']) if job.get('backup_id') else ''}   # what its backups are filed under on the server
export PBS_PASSWORD_FILE={q(job['password_file'])}
export PBS_FINGERPRINT={q(job.get('fingerprint', ''))}
NOTES={q(notes)}; mkdir -p "$(dirname "$NOTES")"
fail() {{ echo "FAILED: $*"; {alert_call_bash('"❌ PBS backup ' + _bash_dq(job['name']) + ' failed on $(uname -n)" 15158332 "$*" "Proxmox Backup Server" ' + q(job['name']), "BM_DISCORD=1 ")}; exit 1; }}
echo "=== $(date) — backing up to $PBS_REPOSITORY"
# 📂 a folder whose disk isn't mounted looks empty: backed up like that, the clean-up would push out the good backups one
# by one. Such a folder is left out, and while one is, nothing old is removed
SRCS=({" ".join(q(p) for p in job["sources"])}); ALL=({archives})
BM_T0=$(date +%s); AWAY_DAYS={adv_value(job, "away_days")}   # old backups stay while a folder is away (0), for this many days, or are cleaned up all the same (-1)
SINCE="$NOTES.hold-since"; BACKHELD="$NOTES.back-held"
{AWAY_BASH}
how_many() {{   # how many files a folder has; nothing said for very many (the whole system): counting those at every run takes too long
    local N; [ "$1" = / ] && return 0
    N=$(timeout 120 find "${{1%/}}/" -xdev -mindepth 1 ! -type d ! -name .sync ! -name {q(CRUMB_NAME)} -printf x 2>/dev/null | head -c 200001 | wc -c)
    (( $? != 124 && N <= 200000 )) && echo "$N"; return 0
}}
had_files() {{ echo "$NOTES.had-files.$(printf '%s' "$1" | md5sum | cut -c1-12)"; }}
not_mounted() {{   # FOLDER → the place in /etc/fstab it is on, or the usual places for drives, with nothing mounted there
    local T M
    while LC_ALL=C read -r T; do
        T=$(printf '%b' "$T"); [[ "$T" == /?* && "${{1%/}}/" == "${{T%/}}/"* ]] || continue
        findmnt -rn -M "$T" >/dev/null 2>&1 || return 0
    done < <(findmnt -srn -o TARGET 2>/dev/null)
    case "$1" in /mnt/*|/media/*|/run/media/*) ;; *) return 1 ;; esac
    M=$(findmnt -rn -o TARGET -T "$1" 2>/dev/null | tail -n 1)
    case "$M" in /|/mnt|/media|/run|/run/media) return 0 ;; esac
    return 1
}}
GO=(); AWAY=(); EMPTY=0; HERE=(); HAVE=(); FEWER=""
for k in "${{!SRCS[@]}}"; do
    S="${{SRCS[$k]}}"
    if [ ! -e "$S" ]; then
        AWAY+=("$S"); echo "SKIPPED: $S isn't there - is its drive or share away? (Not coming back? Make the job again without it)"; continue
    fi
    if [ -d "$S" ]; then
        if [ -n "$(find "${{S%/}}/" -mindepth 1 ! -type d ! -name .sync ! -name {q(CRUMB_NAME)} -print -quit 2>/dev/null)" ]; then
            N=$(how_many "$S")
            # (was it away or empty at the last runs, and does it hold fewer files than before that? The note has their number. None, as in
            # one of an older version: it can't be told, and the old ones stay a while too)
            WAS=$(cat "$(had_files "$S")" 2>/dev/null)
            if [ -n "$(bm_since_lines "$SINCE" "$S")" ] || {{ [ -z "$WAS" ] && [[ " $(cat "$NOTES.skipped" 2>/dev/null) " == *" $S "* ]]; }}; then
                if [ -z "$WAS" ] || [ -z "$N" ] || (( N < WAS )); then FEWER+="$S is back${{N:+ with $N files}}${{WAS:+ (it had $WAS)}}. "; fi
            fi
            HERE+=("$S"); HAVE+=("$N")
        elif not_mounted "$S"; then
            AWAY+=("$S"); echo "SKIPPED: $S is empty and no disk is mounted there (No disk belongs there? Put any file in it, or make the job again without it)"; continue
        elif [ -e "$(had_files "$S")" ]; then
            AWAY+=("$S"); echo "SKIPPED: $S is empty - is its disk mounted? (Emptied it yourself? rm -f '$(had_files "$S")')"; continue
        else EMPTY=$((EMPTY + 1)); fi
    fi
    GO+=("${{ALL[$k]}}")
done
(( ${{#GO[@]}} )) || fail "nothing to back up: ${{AWAY[*]}} empty or not there - is the disk mounted? No backup was made and no old one removed"
WITHOUT=""; AWAY_HOLD=0
if (( ${{#AWAY[@]}} )); then
    for S in "${{AWAY[@]}}"; do bm_since_add "$SINCE" "" "$S"; done
    if bm_away_over "$SINCE" "${{AWAY[@]}}"; then RULE="Old backups are cleaned up all the same (this job's own choice), so after a while none holds its files"
    else AWAY_HOLD=1; RULE="No old backup is removed until it's back"; (( AWAY_DAYS > 0 )) && RULE="No old backup is removed for $AWAY_DAYS days"; fi
    WITHOUT="Left out, empty or not there now - is the disk mounted? ${{AWAY[*]}}. $RULE (the job's script and its output say more)."
    echo "$RULE."
    # (said when it starts or changes, then once a week)
    if [ "$(cat "$NOTES.skipped" 2>/dev/null)" != "${{AWAY[*]}}" ] || [ -n "$(find "$NOTES.skipped" -mtime +6 2>/dev/null)" ]; then
        {skip_alert}
        printf '%s\n' "${{AWAY[*]}}" > "$NOTES.skipped"
    fi
else rm -f "$NOTES.skipped"; fi
# (proxmox-backup-client never crosses into another filesystem by itself: a disk mounted inside a folder you picked
# would be skipped without a word. Local disks inside them are included, as restic jobs do; network / cloud
# mounts stay out — said in the log)
DEVS=()
while LC_ALL=C read -r M T; do
    M=$(printf '%b' "$M")
    case "$T" in ext2|ext3|ext4|xfs|btrfs|zfs|vfat|exfat|ntfs|ntfs3|fuseblk|f2fs|jfs|bcachefs) ;; *) continue ;; esac
    for S in {" ".join(q(x.rstrip("/") or "/") for x in job["sources"])}; do
        S="${{S%/}}"   # ("/" → "": every disk mounted anywhere counts for a whole-system backup)
        [[ "$M" == "$S"/* ]] && DEVS+=(--include-dev "$M") && echo "including the disk mounted at $M" && break
    done
done < <(findmnt -rn -o TARGET,FSTYPE 2>/dev/null)
OUT=$(mktemp); trap 'rm -f "$OUT"' EXIT
proxmox-backup-client backup "${{GO[@]}}" --backup-id "$BACKUP_ID"{(' --ns ' + q(job['namespace'])) if job.get('namespace') else ''} "${{DEVS[@]}}" 2>&1 | tee "$OUT"
[ "${{PIPESTATUS[0]}}" = 0 ] || {{ rm -f "$OUT"; fail "backup failed"; }}
date +%s > "$NOTES"   # (the daily check reads when it last worked)
[ -n "$FEWER" ] && echo $((BM_T0 + 30 * 86400)) > "$BACKHELD"      # (first this: cut off in between, it would be forgotten)
LATE=()
for k in "${{!HERE[@]}}"; do
    S="${{HERE[$k]}}"; echo "${{HAVE[$k]}}" > "$(had_files "$S")"
    # (looked at again: a drive that went after the first look is in this backup without its files, or with a part)
    if [ ! -d "$S" ] || [ -z "$(find "${{S%/}}/" -mindepth 1 ! -type d ! -name .sync ! -name {q(CRUMB_NAME)} -print -quit 2>/dev/null)" ]; then
        LATE+=("$S"); bm_since_add "$SINCE" "" "$S"
    elif [ -f "$SINCE" ]; then bm_since_drop "$SINCE" "$S"; fi
done
if (( ${{#LATE[@]}} )); then
    AWAY_HOLD=1
    WITHOUT+="${{WITHOUT:+ }}Went away while it was backed up, so this backup doesn't hold all of its files: ${{LATE[*]}}. No old backup was removed."
    echo "WARNING: went away while it was backed up: ${{LATE[*]}}"
fi
if [ -n "$FEWER" ]; then
    FEWER+="Files missing? They're in the backup from before it went away, so this job removes no old backup for 30 days (all as it should be? rm '$BACKHELD')."
    WITHOUT+="${{WITHOUT:+ }}$FEWER"; echo "NOTE: $FEWER"
fi
SKIPPED=$(grep -i "skip mount point" "$OUT" | head -n 20); rm -f "$OUT"
[ -n "$SKIPPED" ] && echo "NOTE: left out (network / cloud / system mounts, not this computer's files): $SKIPPED"
{thin_if}
{f'proxmox-backup-client prune "host/$BACKUP_ID" {keep}' + ((' --ns ' + q(job['namespace'])) if job.get('namespace') else '') + ' || echo "(prune failed — check the datastore permissions)"' if keep else "# no retention set: the datastore's own prune job decides"}
{"fi" if keep else ""}
{alert_call_bash('"✅ PBS backup ' + _bash_dq(job['name']) + ' done on $(uname -n)" ' + str(COLOR_OK) + ' "$WITHOUT" "Proxmox Backup Server" ' + q(job['name']), "BM_DISCORD=1 ")}
echo "=== done"
"""


def pbs_installed_text(job: dict) -> str:
    """The script as it is on disk — what really runs (not what this version would write)."""
    try:
        return (SCRIPTS_DIR / f"{pbs_unit_base(job)}.sh").read_text(errors="replace")
    except OSError as e:
        return f"(its script can't be read: {e.strerror or e} — 🩺 Setup Doctor › 🔄 Rewrite All Job Files writes it again)"


def install_pbs_job(job: dict) -> tuple[bool, str]:
    base = pbs_unit_base(job)
    SCRIPTS_DIR.mkdir(parents=True, exist_ok=True)
    sp = SCRIPTS_DIR / f"{base}.sh"
    put_file(sp, pbs_script(job), 0o700)
    SYSTEMD_USER_DIR.mkdir(parents=True, exist_ok=True)
    put_file(SYSTEMD_USER_DIR / f"{base}.service",
        f"[Unit]\nDescription=backupmanager: Proxmox Backup Server job {job['name']}\nAfter=network-online.target\n\n"
        f"[Service]\nType=oneshot\nNice=10\nIOSchedulingClass=idle\nExecStart={sp}\n", None)
    tm = SYSTEMD_USER_DIR / f"{base}.timer"
    run_systemctl_user("daemon-reload")
    if job.get("schedule") and job["schedule"] != "manual":
        put_file(tm, f"[Unit]\nDescription=Schedule for {base}\n\n[Timer]\nOnCalendar={oncal_days_out(job['schedule'])}\n"
                      "Persistent=true\nRandomizedDelaySec=5m\n\n[Install]\nWantedBy=timers.target\n", None)
        run_systemctl_user("daemon-reload")
        ok, out = run_systemctl_user("enable", "--now", tm.name)
        return (True, f"Scheduled ({job['schedule']}).") if ok else (True, f"⚠️ Saved, but the timer couldn't be "
                                                                         f"switched on: {out.strip()[:200]}")
    return True, "Saved — runs when you start it."


def remove_pbs_job(job: dict) -> None:
    base = pbs_unit_base(job)
    run_systemctl_user("disable", "--now", f"{base}.timer")
    for f in (SYSTEMD_USER_DIR / f"{base}.timer", SYSTEMD_USER_DIR / f"{base}.service", SCRIPTS_DIR / f"{base}.sh"):
        f.unlink(missing_ok=True)
    run_systemctl_user("daemon-reload")


# --- backup providers that speak SSH (no cloud API): the right repository address, and how to put your key there ---
BACKUP_PROVIDERS = {
    "rsyncnet": {
        "title": "rsync.net", "port": 22, "user_hint": "zh1234", "host_hint": "zh1234.rsync.net",
        "restic": "sftp:{user}@{host}:restic/{name}", "borg": "ssh://{user}@{host}/./borg/{name}",
        "key": "ssh-copy-id -i {key}.pub {user}@{host}   (or: cat {key}.pub | ssh {user}@{host} 'dd of=.ssh/authorized_keys oflag=append conv=notrunc')",
        "note": "Borg there: set the job's remote path to borg14 (rsync.net runs several borg versions). Ask rsync.net "
                "to make snapshots (their ZFS snapshots are your undeletable copy)."},
    "borgbase": {
        "title": "BorgBase", "port": 22, "user_hint": "abcd1234", "host_hint": "abcd1234.repo.borgbase.com",
        "restic": "", "borg": "ssh://{user}@{host}/./repo",
        "key": "Paste {key}.pub into BorgBase › Account › SSH Keys, and pick it for this repository "
               "(choose it as an APPEND-ONLY key: backups can be added, never deleted from here).",
        "note": "The repository address is on the repository's page (Copy repo URL) — the user and host are the "
                "repository ID. Pruning: BorgBase does it with a full-access key you keep elsewhere, or 'compaction'."},
    "hetzner": {
        "title": "Hetzner Storage Box", "port": 23, "user_hint": "u123456", "host_hint": "u123456.your-storagebox.de",
        "restic": "sftp://{user}@{host}:23//home/restic/{name}", "borg": "ssh://{user}@{host}:23/./borg/{name}",
        "key": "ssh-copy-id -p 23 -s -i {key}.pub {user}@{host}   (-s: the box only speaks SFTP for this)",
        "note": "Turn on 'SSH support' (and for borg 'External reachability') in Hetzner's Robot / console. Their "
                "automatic snapshots of the box are your undeletable copy."},
}


def provider_repo(pid: str, tool: str, user: str, host: str, name: str) -> str:
    t = BACKUP_PROVIDERS[pid].get(tool) or ""
    return t.format(user=user, host=host, name=name) if t else ""



def remove_snapshot_job(job: dict) -> tuple[bool, str]:
    base = snapshot_unit_base(job)
    trash_save("snapshot", job, [f"/etc/systemd/system/{base}.timer", f"/etc/systemd/system/{base}.service",
                                 _snapshot_lib_dir(base) / f"{base}.sh"], [(f"{base}.timer", "system")])
    return _snapshot_remove_root_files(job)


def _snapshot_remove_root_files(job: dict) -> tuple[bool, str]:
    """Take a snapshot schedule's root files away (its timer stopped first)."""
    base = snapshot_unit_base(job)
    root_systemctl("disable", "--now", f"{base}.timer")
    res = subprocess.run(
        ["sudo", "-n", "rm", "-f", f"/etc/systemd/system/{base}.timer",
         f"/etc/systemd/system/{base}.service", str(_snapshot_lib_dir(base) / f"{base}.sh")],
        capture_output=True, text=True,
    )
    subprocess.run(["sudo", "-n", "systemctl", "daemon-reload"], capture_output=True)
    if res.returncode != 0:
        return False, (res.stderr or res.stdout).strip()
    return True, f"Removed {base} (existing snapshots were kept)."


