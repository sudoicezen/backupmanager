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
systemctl restart backupmanager-rest-server
sleep 1
systemctl is-active --quiet backupmanager-rest-server && echo "✅ rest-server runs on port $PORT (data in $DATA)" || \\
    {{ journalctl -u backupmanager-rest-server -n 20 --no-pager; exit 1; }}
"""


def rest_server_env_text(user: str, pw: str, host: str, port: int) -> str:
    return (f"# Login for your rest-server on {host} (written by backupmanager). Private: chmod 600.\n"
            f"RESTIC_REPOSITORY={shlex.quote(f'rest:http://{user}:{pw}@{host}:{port}/{user}/')}\n")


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
    return f"""#!/usr/bin/env bash
# backupmanager: Proxmox Backup Server job '{job['name']}' — plain script, works without backupmanager.
set -uo pipefail
export PBS_REPOSITORY={q(job['repository'])}
BACKUP_ID="$(uname -n)"{q('-' + job['backup_id']) if job.get('backup_id') else ''}   # what its backups are filed under on the server
export PBS_PASSWORD_FILE={q(job['password_file'])}
export PBS_FINGERPRINT={q(job.get('fingerprint', ''))}
fail() {{ echo "FAILED: $*"; {alert_call_bash('"❌ PBS backup ' + _bash_dq(job['name']) + ' failed on $(uname -n)" 15158332 "$*" "Proxmox Backup Server" ' + q(job['name']), "BM_DISCORD=1 ")}; exit 1; }}
echo "=== $(date) — backing up to $PBS_REPOSITORY"
# (proxmox-backup-client never crosses into another filesystem by itself: a disk mounted inside a folder you picked
# would be skipped without a word. Local disks inside them are included, as restic jobs do; network / cloud
# mounts stay out — said in the log)
DEVS=()
while read -r M T; do
    M=$(printf '%b' "$M")
    case "$T" in ext2|ext3|ext4|xfs|btrfs|zfs|vfat|exfat|ntfs|ntfs3|fuseblk|f2fs|jfs|bcachefs) ;; *) continue ;; esac
    for S in {" ".join(q(x.rstrip("/") or "/") for x in job["sources"])}; do
        S="${{S%/}}"   # ("/" → "": every disk mounted anywhere counts for a whole-system backup)
        [[ "$M" == "$S"/* ]] && DEVS+=(--include-dev "$M") && echo "including the disk mounted at $M" && break
    done
done < <(findmnt -rn -o TARGET,FSTYPE 2>/dev/null)
OUT=$(mktemp); trap 'rm -f "$OUT"' EXIT
proxmox-backup-client backup {archives} --backup-id "$BACKUP_ID"{(' --ns ' + q(job['namespace'])) if job.get('namespace') else ''} "${{DEVS[@]}}" 2>&1 | tee "$OUT"
[ "${{PIPESTATUS[0]}}" = 0 ] || {{ rm -f "$OUT"; fail "backup failed"; }}
mkdir -p {q(str(pbs_ok_file(job).parent))} && date +%s > {q(str(pbs_ok_file(job)))}   # (the daily check reads when it last worked)
SKIPPED=$(grep -i "skip mount point" "$OUT" | head -n 20); rm -f "$OUT"
[ -n "$SKIPPED" ] && echo "NOTE: left out (network / cloud / system mounts, not this computer's files): $SKIPPED"
{f'proxmox-backup-client prune "host/$BACKUP_ID" {keep}' + ((' --ns ' + q(job['namespace'])) if job.get('namespace') else '') + ' || echo "(prune failed — check the datastore permissions)"' if keep else "# no retention set: the datastore's own prune job decides"}
{alert_call_bash('"✅ PBS backup ' + _bash_dq(job['name']) + ' done on $(uname -n)" ' + str(COLOR_OK) + ' "" "Proxmox Backup Server" ' + q(job['name']), "BM_DISCORD=1 ")}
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
    swap_in_script(sp, pbs_script(job))
    SYSTEMD_USER_DIR.mkdir(parents=True, exist_ok=True)
    (SYSTEMD_USER_DIR / f"{base}.service").write_text(
        f"[Unit]\nDescription=backupmanager: Proxmox Backup Server job {job['name']}\nAfter=network-online.target\n\n"
        f"[Service]\nType=oneshot\nNice=10\nIOSchedulingClass=idle\nExecStart={sp}\n")
    tm = SYSTEMD_USER_DIR / f"{base}.timer"
    run_systemctl_user("daemon-reload")
    if job.get("schedule") and job["schedule"] != "manual":
        tm.write_text(f"[Unit]\nDescription=Schedule for {base}\n\n[Timer]\nOnCalendar={oncal_days_out(job['schedule'])}\n"
                      "Persistent=true\nRandomizedDelaySec=5m\n\n[Install]\nWantedBy=timers.target\n")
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
    subprocess.run(["sudo", "-n", "systemctl", "disable", "--now", f"{base}.timer"], capture_output=True)
    res = subprocess.run(
        ["sudo", "-n", "rm", "-f", f"/etc/systemd/system/{base}.timer",
         f"/etc/systemd/system/{base}.service", str(_snapshot_lib_dir(base) / f"{base}.sh")],
        capture_output=True, text=True,
    )
    subprocess.run(["sudo", "-n", "systemctl", "daemon-reload"], capture_output=True)
    if res.returncode != 0:
        return False, (res.stderr or res.stdout).strip()
    return True, f"Removed {base} (existing snapshots were kept)."


