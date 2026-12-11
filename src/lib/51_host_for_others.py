# --- 🏠 HOST BACKUPS FOR SOMEONE ELSE: a locked-down account here, and ONE script for their computer that pushes
# their folders to it (borg append-only backups, or an rsync mirror) over SSH ---
# The owner's choice (2026-12-11): the two people know each other, so the SSH key is made here and travels INSIDE the
# script. What keeps that safe: the key can do one thing only on this server — `restrict` + a forced command (borg
# serve --append-only --restrict-to-path, or rrsync into their folder): no shell, no forwarding, no other folder; the
# script is written readable by you only; their backup password is made on THEIR computer (you can't read their
# backups); and the guest can be revoked here (their key line goes).

GUESTS_HOME = Path("/var/lib/backupmanager/guests")      # the guest accounts' homes (their authorized_keys)
HFO_METHODS = {
    "backup": "📦 Backup — versions, encrypted on their computer (borg; append-only: they can add, never delete)",
    "sync": "🔁 Sync — a plain copy of their folders here (rsync; no versions, and you can read the files)",
}


def hfo_account(name: str) -> str:
    return f"bm-{name}"


def hfo_forced_command(method: str, path: str, quota_gb: int = 0) -> str:
    """What their key may run here — nothing else. A backup can't grow past its quota (their computer, or something
    on it gone wrong, could otherwise fill this computer's disk — and your own backups on it would fail)."""
    if method == "backup":
        q = f" --storage-quota {int(quota_gb)}G" if int(quota_gb or 0) > 0 else ""
        return f"borg serve --append-only --restrict-to-path {path}{q}"
    return f"rrsync {path}"     # (rsync's own restricted mode: only inside that folder; found at setup)


def hfo_key_line(method: str, path: str, pubkey: str, name: str, quota_gb: int = 0) -> str:
    cmd = hfo_forced_command(method, path, quota_gb).replace('"', '')
    return f'restrict,command="{cmd}" {pubkey.strip()} backupmanager-guest-{name}'


HFO_NAME_RE = re.compile(r"[a-z][a-z0-9-]{1,20}")
HFO_PATH_RE = re.compile(r"/[A-Za-z0-9._/-]+")
HFO_ADDR_RE = re.compile(r"[A-Za-z0-9][A-Za-z0-9.-]*")


# Places a guest's folder must never be in (or contain): what root reads or runs, system files, backupmanager's own
# root-owned folders (its guests' keys, root's records). The guest owns its folder: inside any of these, it could
# plant files root uses — a way to become root (review of 2026.12.10.183).
HFO_FORBIDDEN = ("/etc", "/usr", "/boot", "/bin", "/sbin", "/lib", "/lib32", "/lib64", "/libx32", "/proc", "/sys",
                 "/dev", "/run", "/root", "/var/lib", "/var/log", "/var/spool", "/var/cache", "/snap", "/opt/backupmanager", "/usr/local/lib/backupmanager", "/var/lib/backupmanager")


def hfo_path_problem(p: str, home: str = "", others: tuple = ()) -> str:
    """Why a guest's folder can't be here ('' = fine): inside a system place, or holding one (or /home) inside it;
    inside your own home (a sync guest could plant programs that run as you — and you have sudo); inside another
    guest's folder, or holding one (one guest could move or replace another's)."""
    p = os.path.normpath("/" + p.strip("/"))
    for f in HFO_FORBIDDEN:
        if p == f or p.startswith(f + "/"):
            return f"{f} is the system's (or root's) — a guest's folder there could change what root runs"
        if f.startswith(p + "/"):
            return f"{p} holds {f} — give them a folder of their own"
    if p in ("/", "/home", "/srv", "/mnt", "/media", "/opt", "/var") or "/home".startswith(p + "/"):
        return "give them a folder of their own (e.g. /srv/backups/<name>)"
    if home:
        h = os.path.normpath(home)
        if p == h or p.startswith(h + "/") or h.startswith(p + "/"):
            return "not in (or around) your own home folder — what they send could end up running as you"
    for o in others:
        o = os.path.normpath("/" + str(o).strip("/"))
        if p == o or p.startswith(o + "/") or o.startswith(p + "/"):
            return f"{o} is another guest's folder — each guest needs a folder apart from the others"
    return ""


def hfo_check(g: dict, revoke: bool = False) -> None:
    """Everything a root script here is written from — checked again right before (the settings file is yours: a
    hand-edited guest must never become a root command)."""
    p = str(g.get("path", ""))
    if not HFO_NAME_RE.fullmatch(str(g.get("name", ""))) or not HFO_PATH_RE.fullmatch(p) or \
            any(x in (".", "..") for x in p.split("/")) or p.rstrip("/").startswith(str(GUESTS_HOME)) or \
            (not revoke and hfo_path_problem(p)) or \
            ("address" in g and not HFO_ADDR_RE.fullmatch(str(g["address"]))) or \
            ("port" in g and not (str(g["port"]).isascii() and str(g["port"]).isdigit() and 0 < int(g["port"]) < 65536)) or \
            ("server_name" in g and not HFO_ADDR_RE.fullmatch(str(g["server_name"]))) or \
            ("quota_gb" in g and not (str(g["quota_gb"]).isascii() and str(g["quota_gb"]).isdigit())):
        raise ValueError(f"guest settings not safe to use: {g.get('name')!r}")


def hfo_key_write_bash(method: str, path: str, pubkey: str, name: str, quota_gb: int = 0) -> str:
    """The lines that write their ONE key line into "$KEYFILE" (a quoted heredoc: written exactly as made here; rrsync's
    path, found on this computer, filled in after)."""
    line = hfo_key_line(method, path, pubkey, name, quota_gb)
    if method == "sync":
        line = line.replace('command="rrsync ', 'command="@@RR@@ ')
    out = f"cat > \"$KEYFILE\" <<'BM_KEYLINE'\n{line}\nBM_KEYLINE\n"
    if method == "sync":
        out += 'sed -i "s#@@RR@@#$RR#" "$KEYFILE"\n'
    return out


def hfo_server_setup_sh(g: dict, pubkey: str) -> str:
    """Runs once here, as root: the guest's account (no password; their key runs one command only), their folder
    (theirs only — an existing folder is used only when it's empty), the tool, and their one key line."""
    hfo_check(g)
    if not re.fullmatch(r"(ssh-ed25519|ecdsa-sha2-nistp256) [A-Za-z0-9+/=]+( [^\n\"]*)?", pubkey.strip()):
        raise ValueError("unexpected public key")
    q = shlex.quote
    acct, path, home = hfo_account(g["name"]), g["path"].rstrip("/"), GUESTS_HOME / g["name"]
    tool = "borg" if g["method"] == "backup" else "rsync"
    rrsync = ("" if g["method"] == "backup" else
              'RR=$(command -v rrsync || ls /usr/share/doc/rsync/scripts/rrsync /usr/share/rsync/scripts/rrsync '
              '2>/dev/null | head -n 1)\n'
              '[ -n "$RR" ] || { echo "rrsync (rsync\'s restricted mode) wasn\'t found — update rsync, then run '
              'again."; exit 1; }\n'
              '[ -x "$RR" ] || chmod 755 "$RR"\n')
    return f"""#!/usr/bin/env bash
# backupmanager: let {q(g['name'])} push {'backups' if g['method'] == 'backup' else 'a copy of their folders'} to this computer
set -euo pipefail
ACCT={q(acct)}; DATA={q(path)}; HOMEDIR={q(str(home))}; GUESTS={q(str(GUESTS_HOME))}
if ! command -v {tool} >/dev/null 2>&1; then
    apt-get install -y {tool} >/dev/null 2>&1 || dnf install -y {tool} >/dev/null 2>&1 || \\
        pacman -S --needed --noconfirm {tool} >/dev/null 2>&1 || zypper -n install {tool} >/dev/null 2>&1 || true
fi
command -v {tool} >/dev/null || {{ echo "{tool} is needed here — install it, then run this again."; exit 1; }}
{rrsync}# never inside (or holding) what root reads or runs — checked here too, where links on the way are followed
REAL=$(realpath -m -- "$DATA")
for F in {" ".join(HFO_FORBIDDEN)}; do
    case "$REAL/" in "$F"/*) echo "$DATA is inside $F (the system's or root's) — choose another folder (nothing was changed)."; exit 1;; esac
    case "$F/" in "$REAL"/*) echo "$DATA holds $F — choose a folder of its own (nothing was changed)."; exit 1;; esac
done
# their folder: a new one — or an existing EMPTY one (a folder with data in it is never handed to them)
if [ -e "$DATA" ] || [ -L "$DATA" ]; then
    if [ -L "$DATA" ] || [ ! -d "$DATA" ] || [ -n "$(ls -A "$DATA" 2>/dev/null)" ]; then
        echo "$DATA is there already and isn't an empty folder — choose a new folder for them (nothing was changed)."
        exit 1
    fi
fi
install -d -m 755 "$GUESTS"
if id "$ACCT" >/dev/null 2>&1; then
    # (again after a revoke: unlocked, its home put right)
    usermod -U -e '' -d "$HOMEDIR" "$ACCT" 2>/dev/null || usermod -e '' -d "$HOMEDIR" "$ACCT"
else
    useradd -r -U -M -d "$HOMEDIR" -s /bin/sh -c "backupmanager guest" "$ACCT"
fi
usermod -p '*' "$ACCT"     # (no password — and not "locked": sshd without PAM refuses locked accounts, keys too)
install -d -m 700 -o "$ACCT" -g "$ACCT" "$HOMEDIR" "$HOMEDIR/.ssh"
install -d -m 700 -o "$ACCT" -g "$ACCT" "$DATA"
# their ONE key: it can run only the command in it, inside $DATA — no shell, no forwarding, nothing else
KEYFILE="$HOMEDIR/.ssh/authorized_keys"
{hfo_key_write_bash(g['method'], path, pubkey, g['name'], int(g.get('quota_gb') or 0))}chown "$ACCT:$ACCT" "$KEYFILE"; chmod 600 "$KEYFILE"
if command -v semanage >/dev/null 2>&1; then   # (SELinux: sshd reads keys only from files labelled for that)
    semanage fcontext -a -t ssh_home_t "$GUESTS/[^/]+/\\.ssh(/.*)?" 2>/dev/null || \\
        semanage fcontext -m -t ssh_home_t "$GUESTS/[^/]+/\\.ssh(/.*)?" 2>/dev/null || true
fi
command -v restorecon >/dev/null 2>&1 && restorecon -R "$HOMEDIR" 2>/dev/null || true
if sshd -T 2>/dev/null | grep -qiE '^(allowusers|allowgroups) '; then
    echo "⚠️ This computer's SSH lets in only some users (AllowUsers / AllowGroups): add $ACCT there, then reload sshd."
fi
if sshd -T 2>/dev/null | grep -qiE '^authorizedkeyscommand [^n]'; then
    echo "⚠️ This computer's SSH takes keys from a command (AuthorizedKeysCommand) — check it reads $KEYFILE too."
fi
echo "✅ $ACCT can push to $DATA (their key can do that, and nothing else)."
"""


def hfo_revoke_sh(g: dict) -> str:
    hfo_check(g, revoke=True)   # (where it is doesn't matter here: a guest set up before a place was refused must still be revocable)
    q = shlex.quote
    return f"""#!/usr/bin/env bash
# backupmanager: stop a guest pushing here — their key goes, their account is locked, anything they run now ends.
# Their data stays (remove it yourself when you're sure).
set -uo pipefail
ACCT={q(hfo_account(g['name']))}; DATA={q(g['path'])}; KEYFILE={q(str(GUESTS_HOME / g['name'] / '.ssh' / 'authorized_keys'))}
rm -f "$KEYFILE" || {{ echo "Couldn't remove $KEYFILE"; exit 1; }}
usermod -L -e 1 "$ACCT" 2>/dev/null || true
pkill -KILL -u "$ACCT" 2>/dev/null || true
[ ! -e "$KEYFILE" ] || exit 1
echo "✅ $ACCT can't push here any more (data kept in $DATA)."
"""


def hfo_client_sh(g: dict, private_key: str, known_hosts_line: str) -> str:
    """The script for THEIR computer: the key, this server pinned, the folders they pick, a daily timer, the first
    push. Their backup password is made there (this computer never sees it)."""
    hfo_check(g)      # (the name, address, port and path go into their script as written: checked first)
    q = shlex.quote
    label = f"{g['name']}-to-{g['server_name']}"
    target = f"ssh://{hfo_account(g['name'])}@{g['address']}:{g['port']}{g['path'].rstrip('/')}"
    tool = "borg" if g["method"] == "backup" else "rsync"
    return f"""#!/usr/bin/env bash
# backupmanager: push your folders to {g['server_name']} ({g['address']}) — {'encrypted backups (borg)' if g['method'] == 'backup' else 'a copy of your folders (rsync)'}.
# Made for '{g['name']}' by the person who runs that server. Run it once (as yourself, not root): it asks which
# folders to send, sets everything up, makes a daily schedule, and sends them the first time.
# KEEP THIS FILE PRIVATE: it holds the key that lets this computer push to that server (it can do nothing else
# there). Delete it after running it — what it sets up keeps working.
set -euo pipefail
[ "$(id -u)" != 0 ] || {{ echo "Run this as yourself, not as root (it asks for sudo only to install {tool})."; exit 1; }}
LABEL={q(label)}
METHOD={q(g['method'])}
TARGET={q(target)}
HOST={q(g['address'])}; PORT={int(g['port'])}; ACCT={q(hfo_account(g['name']))}; DEST={q(g['path'].rstrip('/'))}
DIR="${{XDG_CONFIG_HOME:-$HOME/.config}}/backupmanager-push/$LABEL"
umask 077
mkdir -p "$DIR"

# 1. the tool
if ! command -v {tool} >/dev/null 2>&1; then
    echo "Installing {tool} (asks for your password)…"
    if command -v apt-get >/dev/null; then sudo apt-get install -y {tool}
    elif command -v dnf >/dev/null; then sudo dnf install -y {tool}
    elif command -v pacman >/dev/null; then sudo pacman -S --needed --noconfirm {tool}
    elif command -v zypper >/dev/null; then sudo zypper -n install {tool}
    fi
fi
command -v {tool} >/dev/null || {{ echo "Please install {tool}, then run this again."; exit 1; }}

# 2. the key, and the server pinned (it must be THAT computer — never a stand-in)
cat > "$DIR/key" <<'BM_KEY'
{private_key.strip()}
BM_KEY
chmod 600 "$DIR/key"
printf '%s\\n' {q(known_hosts_line)} > "$DIR/known_hosts"
SSH="ssh -i '$DIR/key' -o IdentitiesOnly=yes -o UserKnownHostsFile='$DIR/known_hosts' -o StrictHostKeyChecking=yes -o BatchMode=yes -o ServerAliveInterval=30 -p $PORT"

# 3. which folders
if [ "$#" -gt 0 ]; then FOLDERS=("$@")
else
    DEF=()
    for f in Documents Pictures Desktop Music Videos; do [ -d "$HOME/$f" ] && DEF+=("$HOME/$f"); done
    echo "Which folders should go to {g['server_name']}? One per line (Tab completes); an empty line ends."
    echo "Just press Enter to send: ${{DEF[*]:-your home folder}}"
    FOLDERS=()
    while read -e -r -p "> " LINE && [ -n "$LINE" ]; do FOLDERS+=("$LINE"); done
    [ "${{#FOLDERS[@]}}" -gt 0 ] || FOLDERS=("${{DEF[@]:-$HOME}}")
fi
REAL=()
for f in "${{FOLDERS[@]}}"; do
    f="${{f/#\\~/$HOME}}"
    if [ -d "$f" ] && [ "$(cd "$f" && pwd)" != / ]; then REAL+=("$(cd "$f" && pwd)")
    else echo "  (skipped: $f — not a folder, or the whole computer)"; fi
done
[ "${{#REAL[@]}}" -gt 0 ] || {{ echo "No folders to send."; exit 1; }}
printf '%s\\n' "${{REAL[@]}}" > "$DIR/folders"
echo "Sending: ${{REAL[*]}}"

# 4. the push script (what the schedule runs)
cat > "$DIR/push.sh" <<'BM_PUSH'
#!/usr/bin/env bash
# backupmanager-push: send the folders listed in "folders" (next to this file) to the backup server
set -uo pipefail
DIR="$(cd "$(dirname "$0")" && pwd)"
source "$DIR/settings"
mapfile -t FOLDERS < "$DIR/folders"
SSH="ssh -i '$DIR/key' -o IdentitiesOnly=yes -o UserKnownHostsFile='$DIR/known_hosts' -o StrictHostKeyChecking=yes -o BatchMode=yes -o ServerAliveInterval=30 -p $PORT"
if [ "$METHOD" = backup ]; then
    export BORG_RSH="$SSH" BORG_PASSCOMMAND="cat '$DIR/password'" BORG_REPO="$TARGET"
    borg create --stats --compression zstd --exclude-caches \\
        --exclude '*/.cache' --exclude '*/.local/share/Trash' \\
        "::{{hostname}}-{{now:%Y-%m-%dT%H:%M:%S}}" "${{FOLDERS[@]}}" || exit 1
    # (the server keeps everything until its owner compacts: pruning here only marks old backups as gone)
    borg prune --keep-daily 7 --keep-weekly 4 --keep-monthly 12 --glob-archives '{{hostname}}-*' || true
else
    for f in "${{FOLDERS[@]}}"; do
        # (named after its whole path — two folders called Documents never land in the same place there)
        rel="${{f#$HOME/}}"; rel="${{rel#/}}"; name="${{rel//\\//__}}"
        rsync -a --delete --partial -e "$SSH" "$f/" "$ACCT@$HOST:$name/" || exit 1
    done
fi
echo "$(date): sent ${{#FOLDERS[@]}} folder(s)"
BM_PUSH
chmod 700 "$DIR/push.sh"
printf 'METHOD=%q\\nTARGET=%q\\nHOST=%q\\nPORT=%q\\nACCT=%q\\n' "$METHOD" "$TARGET" "$HOST" "$PORT" "$ACCT" > "$DIR/settings"

# 5. the backup password — made HERE: the server's owner never sees it, and can't read your backups
if [ "$METHOD" = backup ]; then
    if [ ! -s "$DIR/password" ]; then
        head -c 32 /dev/urandom | base64 | tr -d '\\n=+/' > "$DIR/password"
    fi
    chmod 600 "$DIR/password"
    export BORG_RSH="$SSH" BORG_PASSCOMMAND="cat '$DIR/password'"
    if ! borg info "$TARGET" >/dev/null 2>&1; then
        echo "Making your encrypted backup store on {g['server_name']}…"
        borg init --encryption=repokey-blake2 "$TARGET"
    fi
fi

# 6. every day (and catching up after the computer was off)
UNIT="backupmanager-push-$LABEL"
mkdir -p "$HOME/.config/systemd/user"
cat > "$HOME/.config/systemd/user/$UNIT.service" <<EOF
[Unit]
Description=backupmanager: push my folders to {g['server_name']}
[Service]
Type=oneshot
ExecStart=/bin/bash "$DIR/push.sh"
EOF
cat > "$HOME/.config/systemd/user/$UNIT.timer" <<EOF
[Unit]
Description=backupmanager: push my folders to {g['server_name']} every day
[Timer]
OnCalendar=*-*-* 03:00:00
Persistent=true
RandomizedDelaySec=30min
[Install]
WantedBy=timers.target
EOF
if systemctl --user daemon-reload && systemctl --user enable --now "$UNIT.timer" >/dev/null; then
    # (it runs while you're logged out too only with "linger" — allowed for yourself on most systems)
    if loginctl enable-linger "$(id -un)" 2>/dev/null; then echo "✅ It runs every day, also while you're logged out."
    else echo "✅ It runs every day while you're logged in (and catches up when you log in)."; fi
else
    echo "⚠️ Couldn't set up the daily run here — run $DIR/push.sh yourself, or from cron."
fi

# 7. the first push
echo "Sending now (the first time sends everything)…"
/bin/bash "$DIR/push.sh"
echo
echo "✅ Done. Settings, key and the list of folders: $DIR"
echo "   Change the folders: edit $DIR/folders.  Send now: bash $DIR/push.sh"
if [ "$METHOD" = backup ]; then
    echo "⚠️ Your backup password is in $DIR/password — without it the backups can't be opened, not even by you."
    echo "   Keep a copy somewhere else (a password manager, or printed)."
fi
echo "You can delete this script now."
"""


HFO_LEARN = {
    "who": """Who is it for?

A short name for the person or computer that will send its backups here — it names their account on this
computer and their folder (letters, digits and - only).""",
    "where": """Where their data goes

A folder on this computer — theirs alone: their account can write only there, and nobody else can read it.
Put it on a disk with room for their data, and its history (backups keep versions).

Tip: a ZFS dataset or Btrfs subvolume of its own lets you give it a size limit and take snapshots of it.""",
    "method": """Backup or sync?

• Backup (recommended) — borg keeps versions, encrypted on THEIR computer with a password made there: you store
  their backups but can't read them. Append-only: if their computer is taken over (ransomware), it can add backups
  but never delete the ones here. Pruning on their side only marks old backups as gone; the space comes back when
  the store here is compacted — which makes those deletions final, so look at `borg list` (as the guest's
  account) first: deletions you don't expect may mean their computer was taken over.
• Sync — rsync keeps a plain copy of their folders here (a mirror: what they delete goes here too, at the next run).
  No versions, and the files are readable here (as root — the folder is the guest's own). Pair it with snapshots of
  that folder here (ZFS/Btrfs snapshot schedules) so a deletion or ransomware there can be undone.""",
    "reach": """How do they reach this computer?

Their computer connects to this one with SSH. Type the name or address they will use:

• On the same home network: this computer's name (name.local) or its address (192.168.…).
• From elsewhere (over the internet): your home's public address or a dynamic-DNS name, with the SSH port
  forwarded to this computer on your router — or both computers on a WireGuard tunnel (🔐 WireGuard). The key can do
  nothing but push their backups, but an SSH port open to the internet still gets knocked on: use a non-standard
  port and keep this computer updated.""",
    "summary": """What happens now

1. A terminal shows the steps that run here as root (read them): their account (no password), their folder, and
   their one key line — it can only push into that folder.
2. A script for their computer is written to your home folder, readable only by you. Give it to them privately
   (in person, on a USB stick, or an encrypted message — not plain email): it holds the key.
3. They run it as themselves: it asks which folders to send, sets up a daily push and sends the first one.

You can stop them pushing at any time: 🏠 Guests › Revoke (their key goes; their data stays).""",
}
