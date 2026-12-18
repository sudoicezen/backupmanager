# --- LOCAL NETWORK SCAN FOR SSH HOSTS ---
NETSCAN_MAX_HOSTS = 4096
CUSTOM_CHOICE = "__custom__"
SSH_PORT_CHOICES: list[tuple[str, str]] = [
    ("22 — standard SSH", "22"),
    ("2222 — common alternate (containers, NAS apps)", "2222"),
    ("22 and 2222", "22,2222"),
    ("8022 — Termux / Android", "8022"),
    ("✏️ Custom port(s)…", CUSTOM_CHOICE),
]  # refuse anything bigger than a /20 so a typo can't start a huge scan


def local_ipv4_networks() -> list[dict]:
    """IPv4 networks this computer is on (skips loopback and container/VM bridges)."""
    nets: list[dict] = []
    skip_prefixes = ("lo", "docker", "veth", "br-", "virbr", "vnet", "cni", "flannel", "podman", "tailscale", "zt")
    if shutil.which("ip"):
        try:
            res = subprocess.run(["ip", "-4", "-o", "addr", "show"], capture_output=True, text=True, timeout=5)
            for line in res.stdout.splitlines():
                m = re.search(r"^\d+:\s+(\S+)\s+inet\s+(\d+\.\d+\.\d+\.\d+/\d+)", line)
                if not m or m.group(1).startswith(skip_prefixes):
                    continue
                iface = ipaddress.ip_interface(m.group(2))
                if iface.ip.is_loopback or iface.ip.is_link_local:
                    continue
                net = iface.network
                note = ""
                if net.prefixlen < 22:
                    # Very large LANs: scan the /24 around this computer by default.
                    net = ipaddress.ip_network(f"{iface.ip}/24", strict=False)
                    note = f" (narrowed from /{iface.network.prefixlen})"
                nets.append({"cidr": str(net), "iface": m.group(1), "ip": str(iface.ip), "note": note})
        except Exception:
            pass
    if not nets:
        # Fallback: the address used for outbound traffic (no packets are actually sent).
        try:
            with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as s:
                s.connect(("192.0.2.1", 9))
                ip = s.getsockname()[0]
            if not ip.startswith("127."):
                nets.append({"cidr": str(ipaddress.ip_network(f"{ip}/24", strict=False)), "iface": "?",
                             "ip": ip, "note": ""})
        except OSError:
            pass
    seen: set[str] = set()
    return [n for n in nets if not (n["cidr"] in seen or seen.add(n["cidr"]))]


def parse_ports(text: str) -> list[int]:
    ports = []
    for part in re.split(r"[,\s]+", text.strip()):
        if part.isdecimal() and 0 < int(part) < 65536:
            ports.append(int(part))
    return list(dict.fromkeys(ports)) or [22]


def scan_network_for_ssh(cidr: str, ports: list[int], progress: dict, cancel: threading.Event,
                         workers: int = 128, timeout: float = 0.6) -> tuple[list[dict], str]:
    """TCP-connect to each address/port; anything that answers with an SSH banner is listed."""
    try:
        net = ipaddress.ip_network(cidr.strip(), strict=False)
    except ValueError as e:
        return [], f"Not a valid network: {e}"
    if net.version != 4:
        return [], "Only IPv4 networks can be scanned."
    hosts = list(net.hosts()) or [net.network_address]
    if len(hosts) > NETSCAN_MAX_HOSTS:
        return [], f"{cidr} has {len(hosts)} addresses — use a /20 or smaller (e.g. a /24)."
    targets = [(str(ip), p) for ip in hosts for p in ports]
    lock = threading.Lock()
    progress.update(total=len(targets), done=0, found=0, phase=f"Scanning {net} on port(s) {', '.join(map(str, ports))}")

    def probe(target: tuple[str, int]) -> dict | None:
        ip, port = target
        if cancel.is_set():
            return None
        result = None
        try:
            with socket.create_connection((ip, port), timeout=timeout) as s:
                s.settimeout(1.5)
                try:
                    banner = s.recv(256).decode("utf-8", "replace").strip()
                except (socket.timeout, OSError):
                    banner = ""
            result = {"ip": ip, "port": port, "banner": banner, "ssh": banner.startswith("SSH-")}
        except OSError:
            pass
        with lock:
            progress["done"] += 1
            if result and result["ssh"]:
                progress["found"] += 1
        return result

    with concurrent.futures.ThreadPoolExecutor(max_workers=workers) as ex:
        found = [r for r in ex.map(probe, targets) if r and r["ssh"]]
    if cancel.is_set():
        progress["phase"] = "Stopped"
    else:
        progress["phase"] = "Looking up host names…"

        def name_of(ip: str) -> str:
            try:
                return socket.gethostbyaddr(ip)[0]
            except OSError:
                return ""

        with concurrent.futures.ThreadPoolExecutor(max_workers=32) as ex:
            names = dict(zip([r["ip"] for r in found], ex.map(name_of, [r["ip"] for r in found])))
        for r in found:
            r["name"] = names.get(r["ip"], "")
    for r in found:
        r.setdefault("name", "")
    found.sort(key=lambda r: (ipaddress.ip_address(r["ip"]), r["port"]))
    return found, ""


def _free_local_port() -> int:
    """A free port for rclone's live progress: below the ones Linux gives to outgoing connections (32768 on)."""
    for _ in range(50):
        with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as s, contextlib.suppress(OSError):
            s.bind(("127.0.0.1", 21000 + secrets.randbelow(10000)))
            return s.getsockname()[1]
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as s:
        s.bind(("127.0.0.1", 0))
        return s.getsockname()[1]


_DRY_RUN_RE = re.compile(r"(?:NOTICE|INFO)\s*:\s*(.+?): Skipped (?:copy|update modification time)")


def parse_dry_run_items(log_text: str) -> list[str]:
    """Paths rclone reported it *would* copy in a --dry-run log."""
    items = []
    for ln in log_text.splitlines():
        m = _DRY_RUN_RE.search(ln)
        if m:
            items.append(m.group(1).strip())
    return items


# --- REMOTE SSH HARDENING ---
# This helper is uploaded to the host and run there with sudo. It writes one drop-in file and
# never edits sshd_config itself (except adding the standard Include line if it's missing).
# Before reloading sshd it arms a rollback that restores the old settings unless the app
# proves, with a brand-new connection, that it can still log in.
SSHD_HELPER_SCRIPT = r'''#!/bin/sh
# backupmanager remote sshd hardening helper. Run as root:
#   sh helper status [CLIENT_IP] | apply NEW_DROPIN TOKEN [WAIT_SECONDS] | remove | reload
set -u
SSH_ETC=${BACKUPMANAGER_SSH_ETC:-/etc/ssh}
STATE_DIR=${BACKUPMANAGER_STATE_DIR:-/var/lib/backupmanager}
DROPIN_DIR="$SSH_ETC/sshd_config.d"
DROPIN="$DROPIN_DIR/01-backupmanager-hardening.conf"
MAIN="$SSH_ETC/sshd_config"
STAMP=$(date +%Y%m%d-%H%M%S)
SSHD=$(command -v sshd 2>/dev/null || echo /usr/sbin/sshd)
INCLUDE_RE='^[[:space:]]*Include[[:space:]]+/etc/ssh/sshd_config\.d/\*\.conf'
# openSUSE Tumbleweed / Leap 16 keep the distro's settings in /usr/etc/ssh/sshd_config (it includes sshd_config.d
# itself) and may have no /etc/ssh/sshd_config at all: one must never be created then — sshd would read only it,
# and lose every distro default (Subsystem sftp too: SFTP backups would stop)
VENDOR_MAIN=/usr/etc/ssh/sshd_config
has_include() {
    grep -Eq "$INCLUDE_RE" "$MAIN" 2>/dev/null && return 0
    [ ! -e "$MAIN" ] && grep -Eq "$INCLUDE_RE" "$VENDOR_MAIN" 2>/dev/null
}

die() { echo "ERROR: $*"; exit 1; }

[ "$(id -u)" = 0 ] || die "this helper must run as root (via sudo)"
[ -x "$SSHD" ] || die "sshd was not found on this host"
# sshd -t / -T refuse to run without this directory (missing while a socket-activated sshd is idle).
[ -d /run/sshd ] || mkdir -p -m 0755 /run/sshd 2>/dev/null

VER=$(ssh -V 2>&1 | sed -n 's/^OpenSSH_\([0-9][0-9]*\)\.\([0-9][0-9]*\).*/\1.\2/p')
if [ -n "$VER" ]; then MAJ=${VER%%.*}; MIN=${VER#*.}; else MAJ=0; MIN=0; fi

reload_sshd() {
    if command -v systemctl >/dev/null 2>&1; then
        for u in ssh sshd; do
            if systemctl is-active --quiet "$u.service" 2>/dev/null; then
                systemctl reload "$u.service" && return 0
            fi
        done
        for u in ssh sshd; do
            # Socket-activated and idle: the next connection starts sshd with the new settings.
            systemctl is-active --quiet "$u.socket" 2>/dev/null && return 0
        done
    fi
    for f in /run/sshd.pid /var/run/sshd.pid; do
        [ -f "$f" ] && kill -HUP "$(cat "$f")" 2>/dev/null && return 0
    done
    service ssh reload 2>/dev/null || service sshd reload 2>/dev/null || rc-service sshd reload 2>/dev/null
}

same() {   # two files alike (cmp isn't on every small server: it read as "is the disk full?")
    [ -f "$1" ] && [ -f "$2" ] || return 1
    if command -v cmp >/dev/null 2>&1; then cmp -s "$1" "$2"; else [ "$(cksum < "$1")" = "$(cksum < "$2")" ]; fi
}

to_disk() {   # written out now, not in half a minute (an older sync takes no file names: then everything)
    for f in "$@"; do [ -e "$f" ] || continue; sync "$f" 2>/dev/null || { sync; return 0; }; done
}

show_effective() {
    "$SSHD" -T 2>/dev/null | grep -Ei '^(port|passwordauthentication|kbdinteractiveauthentication|permitrootlogin|pubkeyauthentication|allowusers|denyusers|allowgroups|denygroups|maxauthtries|logingracetime|x11forwarding) ' | sed 's/^/EFFECTIVE /'
}

settle_tries() {   # an earlier try still waiting to be undone: undone now - its wait went on, and took the settings made after it away
    # again later (or, after "remove", put an earlier hardening back) while the app said otherwise. One that was confirmed stays
    for R in "$STATE_DIR"/restore-*.sh; do
        [ -f "$R" ] || continue
        T=${R##*/restore-}; T=${T%.sh}
        if [ -f "/tmp/backupmanager-ssh-confirm-$T" ]; then rm -f "$R" "/etc/systemd/system/backupmanager-ssh-rollback-boot-$T.service" "/etc/systemd/system/multi-user.target.wants/backupmanager-ssh-rollback-boot-$T.service"
        else sh "$R" >/dev/null 2>&1; rm -f "$R"; fi
    done
}
case "${1:-}" in
status)
    echo "OPENSSH=$VER"
    echo "CLIENT_IP=${2:-}"
    if [ -f "$DROPIN" ]; then echo "DROPIN=present"; sed 's/^/DROPIN_LINE /' "$DROPIN"; else echo "DROPIN=absent"; fi
    if has_include; then echo "INCLUDE=yes"; else echo "INCLUDE=no"; fi
    show_effective
    ;;
apply)
    NEW=${2:?new config file}; TOKEN=${3:?token}; WAIT=${4:-120}
    if [ "$MAJ" -lt 8 ] || { [ "$MAJ" -eq 8 ] && [ "$MIN" -lt 2 ]; }; then
        die "OpenSSH ${VER:-unknown} is too old: settings files in sshd_config.d need OpenSSH 8.2 or newer"
    fi
    mkdir -p "$DROPIN_DIR" "$STATE_DIR" || die "cannot create $DROPIN_DIR"
    cp "$0" "$STATE_DIR/sshd-helper.sh"
    RESTORE="$STATE_DIR/restore-$TOKEN.sh"
    [ -L "$MAIN" ] && MAIN=$(readlink -f "$MAIN")      # (a link into a dotfiles folder stays one)
    [ -f "$MAIN" ] || has_include || die "$MAIN doesn't exist and no Include of sshd_config.d was found — not changing it"
    settle_tries
    # (every copy is checked before anything is touched: on a full disk they were empty, and sshd_config was emptied with them)
    ADDED=0
    if [ -f "$DROPIN" ]; then
        cp -p "$DROPIN" "$DROPIN.bak-$STAMP" && same "$DROPIN" "$DROPIN.bak-$STAMP" || { rm -f "$DROPIN.bak-$STAMP"; die "couldn't make a copy of $DROPIN (is the disk full?) - nothing was changed"; }
    fi
    if ! has_include; then
        cp -p "$MAIN" "$MAIN.bak-backupmanager-$STAMP" && same "$MAIN" "$MAIN.bak-backupmanager-$STAMP" && cp -p "$MAIN" "$MAIN.bm-new" && \
            { echo "Include /etc/ssh/sshd_config.d/*.conf"; cat "$MAIN"; } > "$MAIN.bm-new" && [ "$(tail -n +2 "$MAIN.bm-new" | cksum)" = "$(cksum < "$MAIN")" ] || {
            rm -f "$MAIN.bm-new" "$MAIN.bak-backupmanager-$STAMP"; die "couldn't make a copy of $MAIN (is the disk full?) - nothing was changed"; }
        ADDED=1
    fi
    {
        echo '#!/bin/sh'
        if [ -f "$DROPIN" ]; then echo "mv -f '$DROPIN.bak-$STAMP' '$DROPIN'"; else echo "rm -f '$DROPIN'"; fi
        [ "$ADDED" = 1 ] && echo "cp -p '$MAIN.bak-backupmanager-$STAMP' '$MAIN'"
        echo "rm -f '$STATE_DIR/restore-$TOKEN.sh' /etc/systemd/system/multi-user.target.wants/backupmanager-ssh-rollback-boot-$TOKEN.service /etc/systemd/system/backupmanager-ssh-rollback-boot-$TOKEN.service"
        # (at a start sshd comes after this, with the old settings: asked to reload then, it and this would wait for each other)
        echo "[ \"\$1\" = boot ] || sh '$STATE_DIR/sshd-helper.sh' reload"
        echo "echo 'backupmanager: SSH hardening was rolled back'"
    } > "$RESTORE"
    if ! sh -n "$RESTORE" 2>/dev/null || ! tail -n 1 "$RESTORE" 2>/dev/null | grep -q "rolled back" || ! same "$0" "$STATE_DIR/sshd-helper.sh"; then
        rm -f "$RESTORE" "$MAIN.bm-new"; die "couldn't write the undo (is the disk full?) - nothing was changed"
    fi
    # (also at the next start: locked out, people switch the server off and on - the wait below was gone then, and the new
    # settings stayed for good. It does nothing once the restore script is gone: confirmed, or done)
    BOOT=/etc/systemd/system/backupmanager-ssh-rollback-boot-$TOKEN.service
    if command -v systemctl >/dev/null 2>&1 && [ -d /run/systemd/system ]; then
        printf '[Unit]\nDescription=backupmanager: undo SSH settings that were not confirmed\nConditionPathExists=%s\nBefore=ssh.service sshd.service\nAfter=local-fs.target\n\n[Service]\nType=oneshot\nTimeoutStartSec=30\nExecStart=/bin/sh %s boot\n\n[Install]\nWantedBy=multi-user.target\n' "$RESTORE" "$RESTORE" > "$BOOT" 2>/dev/null
        systemctl daemon-reload >/dev/null 2>&1; systemctl enable "$(basename "$BOOT")" >/dev/null 2>&1
    fi
    # (on the disk before the new settings are: after a power cut these files were there but empty, and nothing was undone)
    to_disk "$RESTORE" "$STATE_DIR/sshd-helper.sh" "$DROPIN.bak-$STAMP" "$MAIN.bak-backupmanager-$STAMP" "$BOOT" "$STATE_DIR" "$DROPIN_DIR" /etc/systemd/system /etc/systemd/system/multi-user.target.wants
    [ "$ADDED" = 1 ] && to_disk "$MAIN.bm-new"
    if [ "$ADDED" = 1 ]; then mv -f "$MAIN.bm-new" "$MAIN" || { rm -f "$RESTORE" "$MAIN.bm-new"; die "could not write $MAIN - nothing was changed"; }; fi
    install -m 0644 "$NEW" "$DROPIN" || { sh "$RESTORE" >/dev/null 2>&1; die "could not write $DROPIN"; }
    # Fedora/RHEL: sshd only reads files carrying the etc_t label.
    command -v restorecon >/dev/null 2>&1 && restorecon -F "$DROPIN" "$MAIN" 2>/dev/null
    if ! ERR=$("$SSHD" -t 2>&1); then
        sh "$RESTORE" >/dev/null 2>&1
        die "sshd rejected the new settings, so nothing was changed: $ERR"
    fi
    CONFIRM="/tmp/backupmanager-ssh-confirm-$TOKEN"
    TMPFILES="/tmp/backupmanager-sshd-helper-$TOKEN.sh /tmp/backupmanager-sshd-new-$TOKEN.conf /tmp/backupmanager-sshd-out-$TOKEN.txt"
    # (looked at every second: confirmed, then restarted within the wait, the new settings were undone all the same)
    WATCH="i=0; while [ \$i -lt $WAIT ] && [ ! -f '$CONFIRM' ] && [ -f '$RESTORE' ]; do sleep 1; i=\$((i+1)); done; [ -f '$RESTORE' ] || exit 0; if [ -f '$CONFIRM' ]; then rm -f '$CONFIRM' '$RESTORE'; systemctl disable $(basename "$BOOT") >/dev/null 2>&1; rm -f '$BOOT'; else sh '$RESTORE'; fi; rm -f $TMPFILES"
    if command -v systemd-run >/dev/null 2>&1 && \
       systemd-run --quiet --unit="backupmanager-ssh-rollback-$TOKEN" /bin/sh -c "$WATCH" 2>/dev/null; then
        echo "ROLLBACK=armed (systemd, ${WAIT}s)"
    else
        setsid /bin/sh -c "$WATCH" >/dev/null 2>&1 </dev/null &
        echo "ROLLBACK=armed (background, ${WAIT}s)"
    fi
    to_disk "$DROPIN" "$MAIN" "$DROPIN_DIR" "$SSH_ETC"
    if ! reload_sshd; then
        sh "$RESTORE" >/dev/null 2>&1
        die "could not reload sshd; the old settings were restored"
    fi
    [ "$ADDED" = 1 ] && echo "NOTE=added 'Include /etc/ssh/sshd_config.d/*.conf' to the top of $MAIN (backup kept)"
    echo "APPLIED=yes"
    show_effective
    # Optional checks: "user=U,host=H,addr=A" specs, answered by sshd's own Match evaluation.
    shift 4 2>/dev/null || shift $#
    for SPEC in "$@"; do
        V=$("$SSHD" -T -C "$SPEC" 2>/dev/null | awk 'tolower($1)=="passwordauthentication"{print $2; exit}')
        echo "CHECK $SPEC passwordauthentication=${V:-unknown}"
    done
    ;;
remove)
    settle_tries
    if [ -f "$DROPIN" ]; then
        mv -f "$DROPIN" "$DROPIN.removed-$STAMP"
        if ! ERR=$("$SSHD" -t 2>&1); then
            mv -f "$DROPIN.removed-$STAMP" "$DROPIN"
            die "sshd config test failed, nothing was changed: $ERR"
        fi
        reload_sshd
        echo "REMOVED=yes (old file kept as $DROPIN.removed-$STAMP)"
    else
        echo "REMOVED=nothing to remove"
    fi
    show_effective
    ;;
reload)
    reload_sshd
    ;;
*)
    die "usage: $0 status|apply|remove|reload"
    ;;
esac
'''

HARDEN_ROLLBACK_SECONDS = 120


def harden_confirm_cmd(out: str, confirm: str, helper: str, new_conf: str) -> str:
    """What a brand-new login runs on the host: says what was applied, and confirms it. (Read FIRST: the host's own wait sees the confirm
    within a second and clears these files — every success then read as "nothing was changed".)"""
    q = shlex.quote
    return (f"cat {q(out)}; if grep -q '^APPLIED=yes' {q(out)}; then touch {q(confirm)}; sleep 2; fi; "
            f"rm -f {q(out)} {q(helper)} {q(new_conf)}")


def ssh_config_hosts(path: Path | None = None) -> list[dict]:
    """Named hosts from ~/.ssh/config (wildcard patterns skipped), with HostName/User/Port if set."""
    path = path or (SSH_DIR / "config")
    try:
        lines = path.read_text(errors="replace").splitlines()
    except OSError:
        return []
    hosts: list[dict] = []
    current: list[dict] = []
    for raw in lines:
        line = raw.split("#", 1)[0].strip()
        if not line:
            continue
        key, val = (re.split(r"\s*=\s*|\s+", line, maxsplit=1) + [""])[:2]      # ("Host nas", "Host<tab>nas", "Host = nas": ssh takes them all)
        key, val = key.lower(), val.strip()
        if key == "match":
            current = []
        elif key == "host":
            current = [{"alias": a, "host": a, "user": "", "port": "", "key_file": ""}
                       for a in val.split() if not any(ch in a for ch in "*?!")]
            hosts.extend(current)
        elif current and key in ("hostname", "user", "port", "identityfile"):
            for h in current:
                h[{"hostname": "host", "identityfile": "key_file"}.get(key, key)] = val
    return hosts


def ssh_session_command(h: dict, command: str = "") -> list[str]:
    """An interactive ssh command line for a host from any of the lists."""
    if h.get("alias"):
        args = ["ssh", h["alias"]]  # let ~/.ssh/config supply user, port, key and options
    else:
        args = ssh_base_args(h, batch=False) + [f"{h['user']}@{h['host']}" if h.get("user") else h["host"]]
    if command:
        args = args[:1] + ["-t"] + args[1:] + [command]
    return args


# --- MANAGING REMOTE SYSTEMS: run this same backupmanager on another machine over SSH ---
REMOTE_SCRIPT = "~/.local/bin/backupmanager.py"   # where the copy lives on the remote (expanded there)
REMOTE_MIN_PY = (3, 10)
REMOTE_PROBE = r"""
echo "BM_PY=$(command -v python3 || true)"
python3 -c 'import sys; print("BM_PYVER=%d.%d" % sys.version_info[:2])' 2>/dev/null
f="$HOME/.local/bin/backupmanager.py"
if [ -f "$f" ]; then sed -n 's/^APP_VERSION = "\([^"]*\)".*/BM_RVER=\1/p' "$f" | head -n 1; fi
if [ -r /etc/os-release ]; then . /etc/os-release; echo "BM_OS=$PRETTY_NAME"; echo "BM_OSID=$ID $ID_LIKE"; fi
echo "BM_HOME=$HOME"
for rc in "$HOME/.bashrc" "$HOME/.zshrc"; do
  [ -f "$rc" ] && sed -n 's/^# BM_LOGIN_MODE=\(.*\)$/BM_LOGIN=\1/p' "$rc" | head -n 1
done
[ -e "$HOME/.local/bin/backupmanager" ] && echo "BM_CMD=yes"
echo "BM_SHELL=$(basename "${SHELL:-sh}")"
"""


LOGIN_MODES = [("Don't start it when I log in (just install)", "off"),
               ("Ask each time I log in over SSH (no after 30 s)", "ask"),
               ("Start it every time I log in over SSH (Enter within 3 s = plain shell)", "always")]

# Sent to the remote's python3 on stdin: edits ~/.bashrc (and ~/.zshrc if used) idempotently.
REMOTE_LOGIN_SETUP = r"""
import os, re, sys, pathlib
mode, add_cmd = sys.argv[1], sys.argv[2] == "1"
home = pathlib.Path.home()
BEGIN = "# >>> backupmanager (managed by backupmanager; change it from backupmanager's SSH page) >>>"
END = "# <<< backupmanager <<<"
script = home / ".local/bin/backupmanager.py"
link = home / ".local/bin/backupmanager"
lines = [BEGIN, f"# BM_LOGIN_MODE={mode}",
         'case ":$PATH:" in *":$HOME/.local/bin:"*) ;; *) PATH="$HOME/.local/bin:$PATH"; export PATH ;; esac']
if mode in ("ask", "always"):
    # Only for an interactive SSH login with a terminal: never for scp/rsync/sftp, commands run over
    # ssh (backupmanager's own checks and copies), tmux/screen panes, or a shell opened inside it.
    lines += ['if [ -n "$SSH_TTY" ] && [ -t 0 ] && [ -z "$BACKUPMANAGER_RUNNING$BM_AUTOSTARTED$BM_INSIDE" ] \\',
              '   && [ -z "$TMUX$STY" ] \\',
              '   && [ -f "$HOME/.local/bin/backupmanager.py" ] && command -v python3 >/dev/null 2>&1; then',
              '  case $- in *i*)']
    if mode == "ask":
        lines += ["    printf '\\nStart backupmanager? [y/N] (30 s) '",
                  "    if read -t 30 bm_ans; then case \"$bm_ans\" in y|Y|yes|YES)",
                  '      BACKUPMANAGER_RUNNING=1 python3 "$HOME/.local/bin/backupmanager.py" ;; esac; else echo; fi',
                  "    unset bm_ans ;;"]
    else:
        lines += ["    printf '\\nStarting backupmanager - press Enter within 3 s for a plain shell... '",
                  '    if ! read -t 3 bm_ans; then echo; BACKUPMANAGER_RUNNING=1 python3 "$HOME/.local/bin/backupmanager.py"; fi',
                  "    unset bm_ans ;;"]
    lines += ["  esac", "fi"]
lines.append(END)
block = "\n".join(lines) + "\n"
pat = re.compile(re.escape(BEGIN) + r".*?" + re.escape(END) + r"\n?", re.S)
shell = os.path.basename(os.environ.get("SHELL", ""))


def put(f, text, like):
    # beside the real file (a link stays a link), then swapped in: a full disk leaves the old one whole
    real = f.resolve()
    tmp = real.with_name(f"{real.name}.bm-new-{os.getpid()}")
    try:
        with open(tmp, "w", errors="surrogateescape") as fh:
            if like.exists():
                os.chmod(tmp, like.stat().st_mode & 0o7777)
            fh.write(text)
            fh.flush()
            os.fsync(fh.fileno())
        os.replace(tmp, real)
        fd = os.open(real.parent, os.O_RDONLY)
        try:
            os.fsync(fd)
        finally:
            os.close(fd)
    finally:
        if tmp.exists():
            tmp.unlink()


targets = [home / ".bashrc"]
if (home / ".zshrc").exists() or shell == "zsh":
    targets.append(home / ".zshrc")
for f in targets:
    old = f.read_text(errors="surrogateescape") if f.exists() else ""
    new = pat.sub("", old).rstrip("\n")
    if mode != "remove":
        new = (new + "\n\n" if new else "") + block
    elif new:
        new += "\n"
    if new != old:
        bak = f.with_name(f.name + ".bak-backupmanager")
        if f.exists() and not bak.exists():
            put(bak, old, f)
        put(f, new, f)
        print(f"BM_EDITED={f}")
if mode != "remove" and add_cmd and script.exists():
    if link.is_file() and not link.is_symlink() and "# backupmanager's launcher" in link.read_text(errors="replace"):
        print("BM_CMD=yes")
    elif link.is_symlink() or not link.exists():
        if link.is_symlink():
            link.unlink()
        link.symlink_to("backupmanager.py")      # (the app makes it its quick launcher when it's first opened there)
        print("BM_CMD=yes")
elif link.is_symlink() or (link.is_file() and "# backupmanager's launcher" in link.read_text(errors="replace")):
    link.unlink()
    print("BM_CMD=removed")
if mode == "remove" and sys.argv[3:] == ["purge"] and script.exists():
    script.unlink()
    bak = script.with_name("backupmanager.py.bak")
    if bak.exists():
        bak.unlink()
    print("BM_SCRIPT=removed")
if shell and shell not in ("bash", "zsh", "sh", "dash"):
    print(f"BM_WARN=your login shell is {shell}; only bash and zsh start it automatically")
print("BM_DONE=1")
"""


def _ctl_ok(d: Path) -> bool:
    # ssh adds "/backupmanager-ssh-" + a 40-character hash + ".XXXXXXXXXXXXXXXX" while it sets up: a socket path
    # can only be 107 bytes long (longer = every ssh command fails), and a space or % breaks the option
    return len(str(d)) <= 30 and not re.search(r"[\s%]", str(d))


def ssh_control_dir() -> Path | None:
    """Where shared SSH connections' sockets go: your private runtime folder, or ~/.ssh — never a folder another
    user could write to (they could put a fake socket there and read what's sent over it). ssh can't take a path
    with a space or % in ControlPath, so then a private folder of our own under the temp folder (checked: ours,
    not a link, nobody else can enter it)."""
    for d in (_RUNTIME_DIR, SSH_DIR):
        if (d is SSH_DIR or d.is_dir()) and _ctl_ok(d):
            try:
                d.mkdir(mode=0o700, parents=True, exist_ok=True)
            except OSError:
                pass
            return d
    import stat as _stat
    d = Path(tempfile.gettempdir()) / f"backupmanager-ssh-{os.getuid()}"
    try:
        d.mkdir(mode=0o700, exist_ok=True)
        st = os.lstat(d)
        if _ctl_ok(d) and _stat.S_ISDIR(st.st_mode) and st.st_uid == os.getuid() and not st.st_mode & 0o077:
            return d
    except OSError:
        pass
    return None   # nowhere safe and short enough: don't share connections (one more password prompt at worst)


def ssh_mux_options() -> list[str]:
    """Share one connection between the probe, the copy and the session: one password prompt."""
    d = ssh_control_dir()
    if d is None:
        return []
    return ["-o", "ControlMaster=auto", "-o", f"ControlPath={d}/backupmanager-ssh-%C", "-o", "ControlPersist=120"]


def remote_ssh(h: dict, command: str = "", tty: bool = False, batch: bool = False, raw: bool = False) -> list[str]:
    """ssh argv for `h`. Commands run under `sh -c` so the remote user's login shell (bash, zsh,
    fish…) doesn't matter; raw=True passes the command as is."""
    base = ssh_session_command(h)
    opts = ssh_mux_options() + (["-o", "BatchMode=yes", "-o", "ConnectTimeout=8"] if batch else [])
    args = base[:1] + opts + (["-t"] if tty else []) + base[1:]
    if command:
        args.append(command if raw else "sh -c " + shlex.quote(command))
    return args


def remote_ssh_close(h: dict) -> list[str]:
    """Close OUR shared connection. [] when we didn't share one: a bare `ssh -O exit` would close the one your own
    ~/.ssh/config set up — and every other session riding on it."""
    opts = ssh_mux_options()
    if not opts:
        return []
    base = ssh_session_command(h)
    return base[:1] + opts + ["-O", "exit"] + base[1:]


def parse_remote_probe(out: str) -> dict:
    info = {"python": "", "pyver": "", "version": "", "os": "", "osid": "", "home": "", "login": "",
            "command": "", "shell": ""}
    keys = {"BM_PY": "python", "BM_PYVER": "pyver", "BM_RVER": "version", "BM_OS": "os", "BM_OSID": "osid",
            "BM_HOME": "home", "BM_LOGIN": "login", "BM_CMD": "command", "BM_SHELL": "shell"}
    for line in out.splitlines():
        k, _, v = line.strip().partition("=")
        if k in keys:
            info[keys[k]] = v.strip()
    return info


def remote_python_hint(osid: str) -> str:
    ids = set(osid.lower().split())
    if ids & {"debian", "ubuntu"}:
        return "sudo apt install python3 python3-venv"
    if ids & {"fedora", "rhel", "centos", "rocky", "almalinux"}:
        return "sudo dnf install python3   (RHEL 8: sudo dnf install python3.11)"
    if ids & {"arch", "manjaro", "endeavouros"}:
        return "sudo pacman -S python"
    return "install Python 3.10 or newer with the system's package manager"


def remote_status_text(info: dict | None) -> str:
    if not info:
        return "?"
    if info.get("error"):
        return info["error"]
    if not info.get("python"):
        return "no Python 3"
    if info.get("pyver") and version_tuple(info["pyver"]) < REMOTE_MIN_PY:
        return f"Python {info['pyver']} (needs 3.10+)"
    v = info.get("version")
    if not v:
        return "not installed"
    if version_tuple(v) < version_tuple(APP_VERSION):
        return f"{v} (older)"
    login = {"ask": " · asks at login", "always": " · starts at login"}.get(info.get("login", ""), "")
    if version_tuple(v) > version_tuple(APP_VERSION):
        return f"{v} (newer){login}"
    return f"{v} ✅{login}"


def press_enter(text: str = "\nPress Enter to return to Backup Manager...") -> None:
    """Wait for Enter in the terminal. Ctrl+D counts as Enter (it ended the whole app, before the result was saved)."""
    try:
        input(text)
    except EOFError:
        print()


def proc_stamp(pid: int) -> list:
    """[pid, when it started]: a pid alone is given to another program later. [] = it's gone."""
    try:
        f = Path(f"/proc/{int(pid)}/stat").read_text(errors="replace").rsplit(")", 1)[1].split()
        return [] if f[0] in ("Z", "X") else [int(pid), int(f[19])]
    except (OSError, ValueError, IndexError):
        return []


def proc_still(stamp: list | None) -> bool:
    """Is the program from proc_stamp still running?"""
    return bool(stamp) and proc_stamp(stamp[0]) == list(stamp)


def ssh_key_changed(err: str) -> bool:
    return "identification has changed" in (err or "").lower()


def ssh_key_changed_text(who: str) -> str:
    """The one sign of another computer answering in its place: it was called "unreachable", or "set up a key"."""
    host = who.rsplit("@", 1)[-1]
    return (f"⚠️ {who} answers with ANOTHER host key than before. If you reinstalled that computer, that's why: forget the old one "
            f"(ssh-keygen -R {shlex.quote(host)}) and connect again. If you didn't, something else may be answering in its place: "
            "don't type a password there, and look at that computer itself first.")


def probe_remote_batch(h: dict) -> dict:
    """Key-based (non-interactive) probe for the hosts table; never prompts."""
    try:
        res = subprocess.run(remote_ssh(h, REMOTE_PROBE, batch=True), capture_output=True, text=True,
                             timeout=25, stdin=subprocess.DEVNULL)
    except subprocess.TimeoutExpired:
        return {"error": "no answer"}
    except OSError:
        return {"error": "ssh missing"}
    if res.returncode == 255:
        err = res.stderr.lower()
        if ssh_key_changed(err):
            return {"error": "⚠️ its host key changed"}
        if "permission denied" in err or "password" in err or "publickey" in err:
            return {"error": "needs password/key"}
        return {"error": "unreachable"}
    return parse_remote_probe(res.stdout)


# --- SSH key policy: advanced features only talk to hosts that accept an SSH key ---
# A password is fine for setting SSH up (installing a key, an interactive session). Mounts, sync jobs, backups,
# managing a remote system and WireGuard deployment only run against hosts that let you in with a key.
_SSH_KEY_OK: dict[str, float] = {}
SSH_KEY_SETUP_HINT = ("Set up a key first: Remote & Security → SSH → 🔑 Hosts & Keys → ≡ Actions → ➕ Add Host… (your "
                      "password is used once, to install the key).")


def ssh_key_login_problem(user: str, host: str, port: str | int = 22, key_file: str = "",
                          alias: str = "", shell: bool = True) -> str | None:
    """None if `user@host` lets us in with an SSH key (no password); otherwise why not. shell=False: the key is enough — an
    account that only takes files (SFTP only, "borg serve") refuses every command, and backups to it work."""
    who = alias or (f"{user}@{host}" if user else host)
    ck = f"{who}|{port}|{key_file}|{shell}"      # (apart: "the key is accepted" never stands for "it runs commands")
    if time.time() - _SSH_KEY_OK.get(ck, 0) < 600:
        return None
    if not shutil.which("ssh"):
        return "ssh isn't installed."
    args = ["ssh", "-o", "BatchMode=yes", "-o", "PasswordAuthentication=no", "-o", "KbdInteractiveAuthentication=no",
            "-o", "PreferredAuthentications=publickey", "-o", "ControlMaster=no", "-o", "ControlPath=none",
            "-o", "ConnectTimeout=8", "-o", "StrictHostKeyChecking=accept-new"]
    if not alias and port:      # (an address that names no port: ~/.ssh/config may know one — "-p 22" overruled it)
        args += ["-p", str(port)]
    if key_file:
        args += ["-i", os.path.expanduser(key_file)]
    args += [who, "true"]
    try:
        r = subprocess.run(args, capture_output=True, text=True, errors="replace", timeout=20, stdin=subprocess.DEVNULL)
    except subprocess.TimeoutExpired:
        return f"{who} didn't answer over SSH."
    # (255 = ssh itself couldn't connect or log in; anything else is the answer of the computer that let us in)
    if r.returncode == 0 or (not shell and r.returncode > 0 and r.returncode != 255):
        _SSH_KEY_OK[ck] = time.time()
        return None
    if ssh_key_changed(r.stderr or ""):
        return ssh_key_changed_text(who)
    if r.returncode > 0 and r.returncode != 255:
        return (f"🔒 {who} accepts your SSH key, but this login can't run commands there (an account for files only?). "
                "This needs a login with a normal shell.")
    err = (r.stderr or "").strip().splitlines()[-1:] or [""]
    if re.search(r"permission denied|no more authentication|publickey", err[0], re.I) or not err[0]:
        return f"🔒 {who} doesn't accept an SSH key from you yet (it would need a password). {SSH_KEY_SETUP_HINT}"
    return f"🔒 Couldn't log in to {who} with an SSH key ({err[0][-160:]}). {SSH_KEY_SETUP_HINT}"


def rclone_remote_settings(name: str) -> dict[str, str]:
    rc, out = _run_quiet(["rclone", "config", "show", name.rstrip(":")], timeout=20)
    conf: dict[str, str] = {}
    if rc == 0:
        for line in out.splitlines():
            if "=" in line and not line.startswith("["):
                k, v = line.split("=", 1)
                conf[k.strip()] = v.strip()
    return conf


def rclone_sftp_key_problem(name: str, conf: dict[str, str]) -> str | None:
    """An SFTP remote whose key has a passphrase that rclone knows: ssh itself can't open that key, so rclone is asked."""
    name = name.rstrip(":")
    # (a password beside the key is left out of this one try: it has to be the key that lets us in)
    where = f"{name},pass=:" if conf.get("pass") else f"{name}:"
    rc, out = _run_quiet(["rclone", "lsf", "--max-depth", "1", "--retries", "1", "--contimeout", "10s", where], timeout=60, input="")
    # (it logged in, but the folder the login starts in can't be listed or isn't there: the key is fine)
    if rc == 0 or "error in ListJSON" in out:
        return None
    last = (out.strip().splitlines() or ["no answer"])[-1][-200:]
    return (f"🔒 The rclone remote {name}: couldn't log in to {conf.get('host', 'its SSH server')} with its key ({last}). "
            "Check the key file and its passphrase (Remote Setup → Edit).")


def rclone_signed_in(name: str) -> bool:
    """A cloud remote that has its login (the token a sign-in leaves). An encrypted rclone config can't be looked into here:
    then it's asked whether the remote answers."""
    if rclone_remote_settings(name).get("token", "").strip() not in ("", "{}"):
        return True
    return _run_quiet(["rclone", "lsf", "--max-depth", "1", f"{name.rstrip(':')}:"], timeout=60)[0] == 0


def ssh_policy_problem(locations: list[str]) -> str | None:
    """Mounts, syncs and backups may only use SSH / SFTP with a key. Returns the first problem, or None."""
    for loc in locations:
        loc = (loc or "").strip()
        if not loc:
            continue
        target = None
        if is_ssh_location(loc):                                        # rsync: user@host:/path
            target = (loc.split("@", 1)[0], loc.split("@", 1)[1].split(":", 1)[0], "", "")
        host = r"(?:([^@/]+)@)?(\[[^\]/]+\]|[^:/]+)(?::(\d+))?"      # (an IPv6 address stands in [ ]; ssh wants it without)
        m = (re.match(rf"^sftp:(?://)?{host}[:/]", loc)                # restic sftp:
             or re.match(rf"^ssh://{host}/", loc))                     # borg ssh://
        if m:
            target = (m.group(1) or "", m.group(2).strip("[]"), m.group(3) or "", "")
        rm = re.match(r"^(?:rclone:)?([^/:\s][^:]*):", loc)
        if target is None and rm and (is_rclone_remote(loc) or loc.startswith("rclone:")):
            conf = rclone_remote_settings(rm.group(1))
            if conf.get("type") == "sftp":
                keyed = conf.get("key_file") or conf.get("key_pem") or conf.get("key_use_agent", "").lower() == "true"
                if not keyed and not conf.get("pass") and conf.get("ask_password", "").lower() != "true":
                    return (f"🔒 The rclone remote {rm.group(1)}: names no key file, so it relies on the ssh-agent of your login. "
                            "Scheduled jobs usually can't reach that. Edit the remote (Remote Setup → Edit) and set its "
                            "key file. " + SSH_KEY_SETUP_HINT)
                if not keyed:
                    return (f"🔒 The rclone remote {rm.group(1)}: logs in to {conf.get('host', 'its SSH server')} with "
                            "a password. Mounts, sync jobs and backups only use SSH remotes that log in with a key — "
                            "edit the remote (Remote Setup → Edit) to use a key file instead. " + SSH_KEY_SETUP_HINT)
                if conf.get("key_file") and conf.get("key_file_pass"):
                    why = rclone_sftp_key_problem(rm.group(1), conf)
                    if why:
                        return why
                elif conf.get("key_file"):
                    target = (conf.get("user", ""), conf.get("host", ""), conf.get("port") or 22, conf["key_file"])
        if target and target[1]:
            why = ssh_key_login_problem(*target, shell=False)
            if why:
                return why
    return None


def ssh_host_problem(h: dict) -> str | None:
    """The same rule for a host from the SSH lists (alias from ~/.ssh/config, or user/host/port/key)."""
    if h.get("alias"):
        return ssh_key_login_problem("", h["alias"], 22, "", alias=h["alias"])
    return ssh_key_login_problem(h.get("user", ""), h.get("host", ""), h.get("port") or 22, h.get("key_file", ""))



def ssh_base_args(h: dict, batch: bool = True) -> list[str]:
    args = ["ssh", "-p", str(h.get("port") or 22), "-o", "ConnectTimeout=10"]
    if batch:
        args += ["-o", "BatchMode=yes"]
    if h.get("key_file"):
        args += ["-i", os.path.expanduser(h["key_file"])]
    return args


def parse_networks(text: str) -> tuple[list[str], str]:
    """'192.168.1.0/24, 10.0.0.5' -> normalised networks, or an error message."""
    nets: list[str] = []
    for tok in re.split(r"[,\s]+", (text or "").strip()):
        if not tok:
            continue
        try:
            nets.append(str(ipaddress.ip_network(tok, strict=False)))
        except ValueError:
            return [], f"'{tok}' isn't an IP address or network (use forms like 10.0.0.5 or 192.168.1.0/24)."
    return list(dict.fromkeys(nets)), ""


def parse_user_list(text: str) -> tuple[list[str], str]:
    users = [u for u in re.split(r"[,\s]+", (text or "").strip()) if u]
    for u in users:
        if not re.fullmatch(r"[a-z_][a-z0-9_.-]*\$?", u, re.IGNORECASE):
            return [], f"'{u}' isn't a valid user name."
    return list(dict.fromkeys(users)), ""


def _ip_in_any(ip: str, nets: list[str]) -> bool:
    try:
        addr = ipaddress.ip_address(ip)
    except ValueError:
        return False
    return any(addr in ipaddress.ip_network(n, strict=False) for n in nets)


# "Private" = addresses that can only come from a local/internal network. Loopback is never
# blocked (local tunnels and port forwards must keep working).
PRIVATE_NETS = ["10.0.0.0/8", "172.16.0.0/12", "192.168.0.0/16", "100.64.0.0/10", "169.254.0.0/16",
                "fc00::/7", "fe80::/10"]
LOOPBACK_NETS = ["127.0.0.0/8", "::1/128"]
IP_BLOCK_MODES = [
    ("Don't block by category", "none"),
    ("Block all private / LAN addresses (except the allowed IPs below)", "private"),
    ("Block all public / internet addresses (except the allowed IPs below)", "public"),
    ("Block ALL addresses (except the allowed IPs below) — strict whitelist", "all"),
]


def ip_category_blocks(ip: str, mode: str) -> bool:
    """Would `ip` be caught by the blanket block `mode` (before exceptions)?"""
    try:
        addr = ipaddress.ip_address(ip)
    except ValueError:
        return False
    if _ip_in_any(ip, LOOPBACK_NETS):
        return False
    is_private = _ip_in_any(ip, PRIVATE_NETS)
    return {"all": True, "private": is_private, "public": not is_private}.get(mode, False)


def places_using_host(state: dict, host: str) -> list[str]:
    """Jobs and remotes that name an SSH host's address themselves (they keep their own copy of it): rsync / sync
    jobs, backup repositories (sftp:, rest:, ssh://), replications, the health monitor, rclone SFTP remotes."""
    if not host:
        return []
    pat = re.compile(r"(^|[@/:])" + re.escape(host) + r"($|[:/])")
    out = []
    for kind, j in all_jobs(state):
        name = j.get("plan_id") or j.get("name") or j.get("label") or j.get("id")
        locs = []
        if kind == "sync":
            locs = [j.get("source", "")] + sync_dests(j)
        elif kind in ("restic", "borg", "kopia", "tar"):
            locs = [r["repo"] for r in restic_repos(j)]
        elif kind == "backrest":
            locs = [d.get("uri", "") for d in br_dests(j)]
        if any(pat.search(x or "") for x in locs):
            out.append(f"{kind} job '{name}'")
    for r in state.get("replications", []):
        if r.get("host") == host:
            out.append(f"replication '{r.get('name')}'")
    for h in (state.get("health") or {}).get("hosts") or []:
        hh = h.get("host") if isinstance(h, dict) else str(h).rsplit("@", 1)[-1].rsplit(":", 1)[0]
        if hh == host:
            out.append("the health monitor")
            break
    try:
        for name, cfg in rclone_config_dump().items():
            if cfg.get("type") == "sftp" and cfg.get("host") == host:
                out.append(f"rclone remote '{name}:'")
    except Exception:  # noqa: BLE001
        debug_swallowed("places_using_host: rclone")
    return out


def _migrate_hardening_opts(prev: dict) -> dict:
    """Saved settings from earlier versions used different keys."""
    if prev and "password" in prev and "ip_mode" not in prev:
        # Second version: an allow list meant "block every other address".
        return {**prev, "ip_mode": "all" if prev.get("allow_nets") else "none"}
    if not prev or "allow_users" in prev or "password" in prev:
        return prev or {}
    extras = bool(prev.get("extras"))
    return {
        "password": "no" if prev.get("disable_password") else "keep",
        "root": prev.get("root", "keep"),
        "allow_users": prev.get("users", []), "deny_users": [],
        "allow_nets": prev.get("nets", []), "deny_nets": prev.get("blocked", []),
        "ip_mode": "all" if prev.get("nets") else "none",
        "max_tries": extras, "grace": extras, "no_x11": extras,
        "include_me_user": True, "include_me_ip": True,
    }


def build_sshd_dropin(opts: dict, me_user: str, me_ip: str) -> tuple[str, list[str]]:
    """Make the drop-in text. Only options the user chose are written.

    Allow lists: sshd lets nobody else in once AllowUsers is set, so an IP whitelist also blocks
    every other address. Deny lists win over allow lists (block one PC inside an allowed network).
    """
    notes: list[str] = []
    mode = opts.get("ip_mode", "none")
    allow_users = list(opts.get("allow_users", []))
    allow_nets = list(opts.get("allow_nets", []))
    if allow_users and opts.get("include_me_user", True) and me_user and me_user not in allow_users:
        allow_users.append(me_user)
        notes.append(f"Your login user '{me_user}' is included in the allowed users.")
    if (mode != "none" and opts.get("include_me_ip", True) and me_ip and ip_category_blocks(me_ip, mode)
            and not _ip_in_any(me_ip, allow_nets)):
        allow_nets.append(str(ipaddress.ip_network(me_ip)))
        notes.append(f"Your current address {me_ip} is added to the allowed exceptions.")
    if mode == "all":
        notes.append("Every address that isn't an allowed exception is blocked (strict whitelist).")
    elif mode == "private":
        notes.append("Private / LAN addresses are blocked unless they're an allowed exception. "
                     "Loopback (127.0.0.1, ::1) is never blocked.")
    elif mode == "public":
        notes.append("Public / internet addresses are blocked unless they're an allowed exception. "
                     "Loopback (127.0.0.1, ::1) is never blocked.")

    lines = [
        "# Managed by backupmanager. Delete this file (or use 'Undo Hardening') to undo.",
        f"# Written {datetime.now():%Y-%m-%d %H:%M}",
    ]
    pw_nets = list(opts.get("pw_nets", []))
    if opts.get("password") in ("no", "except"):
        lines += ["PubkeyAuthentication yes", "PasswordAuthentication no", "KbdInteractiveAuthentication no"]
    if opts.get("password") == "except":
        notes.append("Password login is off, except from: " + ", ".join(pw_nets) + ". Everyone else needs a key.")
    if opts.get("root") in ("prohibit-password", "no"):
        lines.append(f"PermitRootLogin {opts['root']}")
    # "Block ALL except" is an allow list (sshd lets nobody else in once AllowUsers is set).
    if mode == "all" and allow_users:
        allow = [f"{u}@{n}" for u in allow_users for n in allow_nets + LOOPBACK_NETS]
    elif mode == "all":
        allow = [f"*@{n}" for n in allow_nets + LOOPBACK_NETS]
    else:
        allow = allow_users
    if allow:
        lines.append("AllowUsers " + " ".join(allow))
    # Private/public blankets are deny rules with the exceptions negated inside the same
    # pattern list (a separate allow rule couldn't override them: deny always wins in sshd).
    exceptions = [f"!{n}" for n in allow_nets]
    category = []
    if mode == "private":
        category = ["*@" + ",".join(PRIVATE_NETS + exceptions)]
    elif mode == "public":
        category = ["*@" + ",".join(["*"] + [f"!{n}" for n in PRIVATE_NETS + LOOPBACK_NETS] + exceptions)]
    deny = list(opts.get("deny_users", [])) + category + [f"*@{n}" for n in opts.get("deny_nets", [])]
    if deny:
        lines.append("DenyUsers " + " ".join(deny))
    if opts.get("max_tries"):
        lines.append("MaxAuthTries 3")
    if opts.get("grace"):
        lines.append("LoginGraceTime 30")
    if opts.get("no_x11"):
        lines.append("X11Forwarding no")
    if opts.get("password") == "except" and pw_nets:
        # A Match block must come after every global setting. "Match all" closes it, so any lines
        # that follow this file in sshd_config are global again.
        lines += [
            "",
            "# Password login is still allowed from these addresses:",
            "Match Address " + ",".join(pw_nets),
            "    PasswordAuthentication yes",
            "    KbdInteractiveAuthentication yes",
            "Match all",
        ]
    return "\n".join(lines) + "\n", notes


def sshd_dropin_lost(old: list[str], new: str) -> list[str]:
    """What the hardening file on the host says now that the new one leaves out or says otherwise (it's replaced as a
    whole), in plain words."""
    def read(lines: list[str]) -> dict:
        out, where = {}, ""
        for ln in lines:
            w = ln.split("#", 1)[0].split(None, 1)
            if not w:
                continue
            if w[0].lower() == "match":
                where = "" if w[-1].strip().lower() == "all" else w[-1].strip()
            else:
                out.setdefault((where, w[0].lower()), (w[0], w[1].strip() if len(w) > 1 else ""))      # (sshd: the first one counts)
        return out
    was, will = read(old), read(new.splitlines())
    said = []
    for (where, key), (name, val) in was.items():
        new_val = will.get((where, key), ("", None))[1]
        if new_val == val:
            continue
        said.append(f"{name} {val}"[:300] + (f" (for {where})" if where else "") +
                    (" — goes: the host's own setting counts again" if new_val is None else f"  →  {new_val[:300]}"))
    return said


def password_exception_checks(opts: dict, user: str) -> list[str]:
    """sshd -T -C specs: one address inside the password exception list, one outside it."""
    nets = opts.get("pw_nets", [])
    if opts.get("password") != "except" or not nets:
        return []
    inside = []
    for n in nets[:2]:
        net = ipaddress.ip_network(n, strict=False)
        # hosts() is a generator for most networks but a plain list for /32 and /31, so wrap it.
        inside.append(str(next(iter(net.hosts()), net.network_address)))
    outside = next((c for c in ("198.51.100.7", "203.0.113.77", "192.0.2.33")
                    if not _ip_in_any(c, nets)), None)
    addrs = inside + ([outside] if outside else [])
    return [f"user={user},host={a},addr={a}" for a in addrs]


def hardening_lockout_problem(opts: dict, me_user: str, me_ip: str) -> str | None:
    """Return why these settings would lock out the current login, or None."""
    allow_users, allow_nets = opts.get("allow_users", []), opts.get("allow_nets", [])
    if me_user in opts.get("deny_users", []):
        return f"'{me_user}' is the user you're logged in as — blocking it would lock you out."
    if me_ip and _ip_in_any(me_ip, opts.get("deny_nets", [])):
        return f"Your own address {me_ip} is in the blocked list — that would lock you out."
    if allow_users and not opts.get("include_me_user", True) and me_user not in allow_users:
        return (f"The allowed users don't include '{me_user}', the user you're logged in as. Tick "
                "'Include my login user' or add it.")
    mode = opts.get("ip_mode", "none")
    if (mode != "none" and me_ip and ip_category_blocks(me_ip, mode) and not opts.get("include_me_ip", True)
            and not _ip_in_any(me_ip, allow_nets)):
        return (f"That block option would block your current address {me_ip}. Tick "
                "'Include my current address' or add it to the allowed exceptions.")
    if mode == "all" and not allow_nets and not (opts.get("include_me_ip", True) and me_ip):
        return "'Block ALL addresses' needs at least one allowed exception."
    if me_user == "root" and opts.get("root") == "no":
        return "You're logging in as root, so 'Never allow root' would lock you out. Set up a normal user first."
    return None


def hardening_is_empty(opts: dict) -> bool:
    return not (opts.get("password") in ("no", "except") or opts.get("root") in ("prohibit-password", "no")
                or opts.get("ip_mode", "none") != "none"
                or opts.get("allow_users") or opts.get("deny_users")
                or opts.get("deny_nets") or opts.get("max_tries") or opts.get("grace") or opts.get("no_x11"))


def parse_harden_status(text: str) -> dict:
    st: dict = {"openssh": "", "client_ip": "", "dropin": False, "include": None, "effective": {},
                "dropin_lines": [], "errors": [], "notes": [], "applied": False, "rollback": "", "removed": "",
                "checks": []}
    for raw in text.splitlines():
        line = raw.rstrip("\r")
        if line.startswith("OPENSSH="):
            st["openssh"] = line.split("=", 1)[1]
        elif line.startswith("CLIENT_IP="):
            st["client_ip"] = line.split("=", 1)[1].strip()
        elif line.startswith("DROPIN="):
            st["dropin"] = line.endswith("present")
        elif line.startswith("INCLUDE="):
            st["include"] = line.endswith("yes")
        elif line.startswith("DROPIN_LINE "):
            st["dropin_lines"].append(line[len("DROPIN_LINE "):])
        elif line.startswith("EFFECTIVE "):
            parts = line[len("EFFECTIVE "):].split(None, 1)
            if parts:
                st["effective"].setdefault(parts[0].lower(), []).append(parts[1] if len(parts) > 1 else "")
        elif line.startswith("ERROR:") or line.startswith("sudo:"):
            st["errors"].append(line)
        elif line.startswith("NOTE="):
            st["notes"].append(line.split("=", 1)[1])
        elif line.startswith("APPLIED=yes"):
            st["applied"] = True
        elif line.startswith("ROLLBACK="):
            st["rollback"] = line.split("=", 1)[1]
        elif line.startswith("CHECK "):
            m = re.search(r"addr=([^,\s]+).*passwordauthentication=(\S+)", line)
            if m:
                st["checks"].append({"addr": m.group(1), "password": m.group(2)})
        elif line.startswith("REMOVED="):
            st["removed"] = line.split("=", 1)[1]
    return st


def summarize_effective(st: dict) -> str:
    eff = st.get("effective", {})
    def one(k: str, default: str = "?") -> str:
        return (eff.get(k) or [default])[0]
    allow = " ".join(eff.get("allowusers", [])) or "anyone"
    deny = " ".join(eff.get("denyusers", [])) or "none"
    return (f"Password login: [bold]{one('passwordauthentication')}[/bold] · Root login: [bold]{one('permitrootlogin')}"
            f"[/bold] · Max tries: {one('maxauthtries')}\nAllowed: {allow}\nBlocked: {deny}")


