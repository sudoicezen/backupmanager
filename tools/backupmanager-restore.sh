#!/usr/bin/env bash
# =====================================================================================================
#  backupmanager-restore.sh — rebuild this computer's backups, syncs and mounts from a config backup,
#  WITHOUT backupmanager. Plain bash + standard tools (tar, python3; gpg only for encrypted archives).
#
#    bash backupmanager-restore.sh                      newest backupmanager-config-*.tar.gz[.gpg] next to it
#    bash backupmanager-restore.sh ARCHIVE              a specific archive (local file, or remote:path if rclone
#                                                       is already set up)
#    options:  --yes        don't ask (installs programs, restores settings, enables timers / mounts)
#              --data       also bring back the files that are missing, from each job's newest copy (with --yes: without
#                           asking). Without it, --yes leaves a job with missing files paused
#              --dry-run    only show what would be done
#              --files      a second run with the same backup only looks at the jobs that stayed paused, and leaves your settings
#                           as they are now. With this it puts every file back again
#              --as-root    started with sudo on purpose: set it all up for root, not for you
#              --from=local | --from=cloud   backups that go to several places: look only in the local / USB
#                           ones, or only in the cloud (default: every place that's connected is looked at, and
#                           the newest copy is used)
#
#  What it does, in order — every step is shown before it runs and can be skipped:
#    1. unpacks the archive (asks for the passphrase if it's encrypted)
#    2. installs the programs the jobs use (rclone, restic, borg, fuse…) with your package manager
#    3. puts every file back: rclone remotes, repository passwords, scripts, systemd units, SSH config & keys,
#       root scripts / units — an existing file that differs is kept as <name>.before-restore-<date>
#    4. adds the fstab lines and crontab lines that are missing (shown first, never replaces the file)
#    5. creates mount points, reloads systemd and turns on the mounts and timers that were on — but not the backup and
#       sync jobs yet
#    6. looks at the folders of every job, next to its newest copy (a backup, or the other side of a sync):
#         nothing missing      → the job is turned on again, as it was
#         files are missing    → you're asked: bring them back (a sync runs the other way round, once) and then turn
#                                it on, or leave the job paused. Nothing that's there is replaced or deleted (but the
#                                files an earlier run of this script had begun to bring back and never finished)
#         can't tell           → its drive isn't connected, or there's no copy: the job stays paused
#
#  Nothing in here is specific to one computer: it reads everything from the archive. It's written next to
#  every config backup, so it's there when you need it. Source: github.com/sudoicezen/backupmanager
# =====================================================================================================
set -o pipefail
YES=0; DATA=0; DRY=0; ARCHIVE=""; FROM=""; FILESTOO=0; ASROOT=0
for a in "$@"; do
    case "$a" in
        --yes|-y) YES=1 ;;
        --data) DATA=1 ;;
        --dry-run|-n) DRY=1 ;;
        --from=*) FROM="${a#--from=}" ;;
        --files) FILESTOO=1 ;;
        --as-root) ASROOT=1 ;;
        -h|--help) sed -n '2,/^# ====.*$/p;' "$0" | head -n 49; exit 0 ;;
        *) ARCHIVE="$a" ;;
    esac
done
STAMP=$(date +%Y%m%d-%H%M%S)
B=$'\e[1m'; G=$'\e[32m'; Y=$'\e[33m'; R=$'\e[31m'; N=$'\e[0m'
[ -t 1 ] || { B=; G=; Y=; R=; N=; }
say()  { printf '%s\n' "$*"; }
step() { printf '\n%s== %s ==%s\n' "$B" "$*" "$N"; }
ok()   { printf '%s✔%s %s\n' "$G" "$N" "$*"; }
warn() { printf '%s!%s %s\n' "$Y" "$N" "$*"; }
die()  { printf '%s✘ %s%s\n' "$R" "$*" "$N" >&2; exit 1; }
ask()  {   # ask "question" [default y|n]
    local def="${2:-y}" r
    if [ "$YES" = 1 ]; then return 0; fi
    # (an empty line is the default; no answer at all - Ctrl-D, the terminal gone - is never a yes)
    read -r -p "$1 [$([ "$def" = y ] && echo Y/n || echo y/N)] " r </dev/tty || { [ "$DRY" = 1 ]; return; }
    r="${r:-$def}"; [[ "$r" =~ ^[Yy] ]]
}
run()  { if [ "$DRY" = 1 ]; then say "   would run: $*"; else "$@"; fi; }
SUDO=""; [ "$(id -u)" = 0 ] || SUDO="sudo"
asroot() { if [ "$DRY" = 1 ]; then say "   would run as root: $*"; else $SUDO "$@"; fi; }
# what was put back and turned on, on the disk before it's said (a power cut seconds later left empty files: systemd never runs those)
to_disk() { [ "$DRY" = 1 ] || sync -f "$HOME" /etc /usr/local /var 2>/dev/null || sync; }
# (under sudo the home folder is root's: settings, keys and files all went there, and your own account had nothing)
[ "$(id -u)" != 0 ] || [ -z "${SUDO_USER:-}" ] || [ "$SUDO_USER" = root ] || [ "$ASROOT" = 1 ] ||
    die "Start it as yourself ($SUDO_USER), without sudo: it asks for your password when it needs it. With sudo everything would be set up for root, not for you. (If that's what you want: --as-root)"
[ "$YES$DRY" != 00 ] || { : </dev/tty; } 2>/dev/null || die "There's no terminal here to ask you anything on. Start it in one (over ssh: ssh -t), or use --yes to go on without questions."

# ---------- 0. the package manager ----------
PM=""
for p in apt-get dnf zypper pacman apk; do command -v "$p" >/dev/null 2>&1 && { PM=$p; break; }; done
pkg_install() {   # pkg_install name… (best effort, one at a time so one missing name doesn't stop the rest)
    local p
    for p in "$@"; do
        case "$PM" in
            apt-get) asroot env DEBIAN_FRONTEND=noninteractive apt-get install -y "$p" ;;
            dnf) asroot dnf install -y "$p" ;;
            zypper) asroot zypper --non-interactive install "$p" ;;
            # (Arch: no installs against an old package list — the system is brought up to date once, first)
            pacman) if [ -z "${PAC_SYNCED:-}" ]; then PAC_SYNCED=1; asroot pacman -Syu --noconfirm --needed "$p"
                    else asroot pacman -S --noconfirm --needed "$p"; fi ;;
            apk) asroot apk add "$p" ;;
            *) warn "No known package manager — install $p yourself."; return 1 ;;
        esac || warn "Couldn't install $p."
    done
}
# (Rocky / Alma / RHEL: restic, rclone and borg come from EPEL, which needs CRB — turned on once, when needed)
epel_once() {
    [ "$PM" = dnf ] && [ -z "${EPEL_DONE:-}" ] || return 0
    EPEL_DONE=1
    grep -qiE '^ID(_LIKE)?=.*(rhel|centos|rocky|almalinux)' /etc/os-release 2>/dev/null || return 0
    grep -qi '^ID=fedora' /etc/os-release 2>/dev/null && return 0
    rpm -q epel-release >/dev/null 2>&1 && return 0
    say "   restic, rclone and borg come from the EPEL repository here — turning it on (and CRB, which it needs)…"
    asroot dnf config-manager --set-enabled crb >/dev/null 2>&1 || true
    asroot dnf install -y epel-release || warn "Couldn't turn on EPEL — install restic / rclone / borg yourself."
}
need() {   # need COMMAND PACKAGE — install if missing
    command -v "$1" >/dev/null 2>&1 && return 0
    say "   $1 isn't installed — installing $2…"
    case "$2" in restic|rclone|borgbackup|borg) epel_once ;; esac
    [ "$PM" = apt-get ] && [ -z "$APT_UPDATED" ] && { asroot apt-get update -qq || say "   ⚠️ refreshing the package lists failed (a broken package source?) — trying anyway"; APT_UPDATED=1; }
    pkg_install "$2"
    command -v "$1" >/dev/null 2>&1
}
need python3 python3 || die "python3 is needed to read the archive's list of files."
need tar tar || die "tar is needed to unpack the archive."   # (not on Rocky / Alma minimal installs)

# ---------- 1. find and unpack the archive ----------
step "1. The config backup"
HERE=$(cd "$(dirname "$0")" && pwd)
if [ -z "$ARCHIVE" ]; then
    # (the newest by the date in its name, not the file's: copied files all get today's. This computer's own before another's)
    ARCHIVE=$(for f in "$HERE"/backupmanager-config-*.tar.gz* "$PWD"/backupmanager-config-*.tar.gz* \
             "$HOME"/backupmanager-config-backups/backupmanager-config-*.tar.gz*; do [ -f "$f" ] || continue
        d=$(printf '%s' "${f##*/}" | grep -oE '[0-9]{8}-[0-9]{6}' | tail -n 1); own=0
        case "${f##*/}" in "backupmanager-config-$(uname -n)-"*) own=1 ;; esac
        printf '%s %s %s\n' "$own" "${d:-0}" "$f"; done | sort -k1,1r -k2,2r | head -n 1 | cut -d" " -f3-)
    [ -n "$ARCHIVE" ] || die "No backupmanager-config-*.tar.gz found next to this script — pass the archive's path."
fi
WORK=$(mktemp -d /tmp/bm-restore-XXXXXX) || die "mktemp failed"
chmod 700 "$WORK"
PKGD=""
trap 'rm -rf "$WORK" ${PKGD:+"$PKGD"}' EXIT
if [[ "$ARCHIVE" == *:* && ! -e "$ARCHIVE" ]]; then
    command -v rclone >/dev/null 2>&1 || die "$ARCHIVE looks like an rclone remote, but rclone isn't set up here. Download the archive (e.g. from the provider's website) and pass the file instead."
    say "Downloading $ARCHIVE…"
    rclone copyto "$ARCHIVE" "$WORK/$(basename "$ARCHIVE")" || die "Download failed."
    ARCHIVE="$WORK/$(basename "$ARCHIVE")"
fi
[ -f "$ARCHIVE" ] || die "$ARCHIVE not found."
say "Using: $ARCHIVE"
TAR="$ARCHIVE"
if [ "$(head -c 2 "$ARCHIVE" | od -An -tx1 | tr -d ' \n')" != "1f8b" ]; then
    need gpg gnupg || need gpg gpg || die "gpg is needed to decrypt this archive."
    say "The archive is encrypted — enter the passphrase you chose when it was made."
    ( umask 077; gpg --quiet --pinentry-mode loopback --no-symkey-cache -o "$WORK/config.tar.gz" -d "$ARCHIVE" </dev/tty ) || die "Couldn't decrypt (wrong passphrase?)."
    TAR="$WORK/config.tar.gz"
fi
mkdir "$WORK/x"
tar -xzf "$TAR" -C "$WORK/x" || die "The archive is damaged (tar failed)."
[ -f "$WORK/x/manifest.json" ] || die "No manifest.json inside — is this a backupmanager config backup?"
X="$WORK/x"

# One python helper reads manifest.json and the saved settings; bash does the work.
cat > "$WORK/h.py" <<'PY'
import json, os, sys, shlex
X = sys.argv[1]; cmd = sys.argv[2]
man = json.load(open(os.path.join(X, "manifest.json")))
HOME = os.path.expanduser("~")
def real(p): return HOME + p[1:] if p.startswith("~/") else p
def no_login(u):   # an address as shown: rest:https://user:pw@host/x → rest:https://host/x
    import re
    return re.sub(r"^((?:[a-z0-9+]+:)?[a-z0-9+]+://)[^/\s]*@", r"\1", u or "", flags=re.I)
def uri_file(u, n):   # an address with a login: given to restic in a file of the kit's own (private) folder
    p = os.path.join(os.path.dirname(os.path.abspath(X)), f"uri-{n}")
    fd = os.open(p, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
    with os.fdopen(fd, "w") as fh:
        fh.write(u + "\n")
    return p
def bare(v):      # a setting, to compare: without logins (a backup may have left them out), nothing in it = not there
    return no_login(v) if isinstance(v, str) else [bare(x) for x in v] if isinstance(v, list) else {k: bare(x) for k, x in v.items() if x not in (None, "", [], {})} if isinstance(v, dict) else v
def differs(a, b, keys):      # (the app writes an hour into the schedule of a sync that had none)
    a, b = ({"schedule": "0 * * * *", "trigger": "manual", **x} if x.get("id") and "source" in x else x for x in (a, b))
    return any((bare(a.get(k)) or None) != (bare(b.get(k)) or None) for k in keys)
def pfile(j):   # the job's password file (the default place when none was chosen)
    return real(j.get("password_file") or f"~/.config/backupmanager/restic-secrets/{j['name']}.pass")
def state():
    for f in man["files"]:
        if f["path"].endswith("/backupmanager/state.json") or f["path"].endswith("/rclone-tui/state.json"):
            try: return json.load(open(os.path.join(X, f["member"])))
            except Exception: pass
    return {}
CFG = HOME + "/.config/backupmanager"
ROOT_UNITS = ("backupmanager-snap-", "rclone-tui-snap-", "backupmanager-backrest-", "backupmanager-check-",
              "backupmanager-drill-", "backupmanager-disk-health", "rclone-sync-", "backupmanager-sync-", "backupmanager-replicate-",
              "backupmanager-outbox-")
def under(p, base): return p == base or p.startswith(base.rstrip("/") + "/")
# (a sync's lists beside its script: backupmanager's SYNC_HELPER_KINDS)
SYNC_LISTS = (".source", ".dests", ".own-excludes", ".skip", ".watch-exclude", ".places")
# (a backup job's lists beside its script: backupmanager's BACKUP_LIST_SUFFIXES)
BACKUP_LISTS = (".sources", ".excludes", ".repos", ".passfiles", ".crumbdests", ".emptyskip", ".folderexcludes", ".emptyprune")
import re
STORED = re.compile(r"\d{8}-\d{6}-[0-9a-f]{10}(-\d+)?")   # (a saved version's name in 🗂 file history)
SSHKEY = re.compile(rb"\s*(-----BEGIN [A-Z0-9 ]*PRIVATE KEY-----|PuTTY-User-Key-File-\d|Bag Attributes|"
                    rb"---- BEGIN SSH2 PUBLIC KEY ----|(ssh|ecdsa|sk-ssh|sk-ecdsa)-\S+ AAAA)")
def path_starts(data, i):      # (backupmanager's _local_path_starts, word for word)
    """Does a path of this computer start at data[i] — or is it the rest of a longer path, or of an address?"""
    c, before = data[i - 1:i] if i else b"", data[max(0, i - 300):max(0, i - 1)]
    if c == b":":
        # "/a:/home/alex" is a list (PATH=, a container's -v); "nas:/home/alex" and "alex@nas:/home/alex" are elsewhere
        head = re.split(rb"[\s\"'=,;(|<>`]", before)[-1]
        last = head.rsplit(b":", 1)[-1]
        if b"@" in last and b"/" not in last:
            return False
        return head in (b"", b".") or any(x in head for x in (b"/", b"$", b"~")) or last in (b"local", b"file")
    if c in (b"n", b"r", b"t") and before[-1:] == b"\\":            # ("\n/home/alex" in a quoted text)
        return True
    if c and c in b"-+@!":      # (systemd's ExecStart=-/…, bash's ${X:-/…})
        return before[-1:] in b"=:-+@!# \t\n\"'"      # (and "#!/home/…", a script's first line)
    if data[max(0, i - 7):i] == b"file://" or re.search(rb"(?:^|[\s\"'])-[A-Za-z]$", data[max(0, i - 3):i]):
        return True             # (-I/home/alex/key: an option and its value in one)
    return re.match(rb"[A-Za-z0-9._~/)\]}\x80-\xff]", c) is None
def remap(data, old, new):
    return re.sub(re.escape(old) + rb"(?=[/\"'\s:;\\]|$)", lambda m: new if path_starts(data, m.start()) else m.group(), data)
def allowed(cat, p):   # (the same rules as backupmanager's own restore: _cfgbak_allowed_dest)
    d, n = os.path.dirname(p), os.path.basename(p)
    if any(ord(c) < 32 or ord(c) == 127 for c in p):      # (a line break in a name was read as a second file)
        return False
    if not p.startswith("/") or "/../" in p + "/" or "/./" in p + "/":
        return False
    if cat == "secrets" and d == "/etc/backupmanager/backrest":
        return n.endswith((".pass", ".env", ".pre.sh", ".pre.strict", ".limits.sh", ".unlock", ".rclone.conf",
                           ".repo")) or ".rclone-" in n
    if cat in ("app", "secrets", "kopia"):
        # (never the program's own files: venv, add-ons, the copies timers run — backupmanager's CFGBAK_PROGRAM_DIRS)
        if p in (CFG + "/bin/bm-alert.py", CFG + "/bin/bm-checkin.sh"):   # (backupmanager's CFGBAK_BIN_KEPT)
            return True
        return under(p, CFG) and not any(under(p, CFG + "/" + d) for d in ("venv", "modules", "official-plugins", "bin"))
    if cat == "rclone":   # (an rclone config — or 🗂 an earlier copy of it, kept where the history rule allows)
        rel = p[len(HOME) + 1:] if under(p, HOME) else ""
        # (or exactly the file THIS computer's rclone uses — RCLONE_CONFIG may give it any name; never any other .conf:
        # a systemd drop-in is one too)
        here = os.environ.get("RCLONE_CONFIG", "")
        # (a file named like an rclone config: never in a "*.d" folder — systemd's and environment.d's drop-ins
        # are .conf files that decide what your services run — and inside ~/.config only in its rclone folder)
        named = under(p, HOME) and n.endswith(".conf") and "rclone" in n and not d.endswith(".d") and (
            not under(p, HOME + "/.config") or under(p, HOME + "/.config/rclone"))
        return named or (bool(here) and under(p, HOME) and
                os.path.realpath(p) == os.path.realpath(here)) or (os.path.basename(d) == "v" and (
            under(p, CFG + "/file-history") or (bool(rel) and bool(STORED.fullmatch(n)) and
                                                not any(x.startswith(".") for x in rel.split("/")))))
    if cat == "units":
        return d == HOME + "/.config/systemd/user" and n.endswith((".service", ".timer", ".path"))
    if cat == "scripts":
        return (d == HOME + "/scripts" and (n.endswith(".sh") or (n.startswith(("restic-backup-", "borg-backup-", "kopia-backup-", "tar-backup-")) and n.endswith(BACKUP_LISTS)))) or \
            (n.startswith("rclone-sync-") and n.endswith((".sh",) + SYNC_LISTS) and under(p, HOME))
    if cat == "ssh":
        return d == HOME + "/.ssh"
    if cat == "sshkeys":   # (a host's key may live elsewhere in your home — never a hidden settings / rc file)
        rel = p[len(HOME) + 1:] if under(p, HOME) else ""
        return d == HOME + "/.ssh" or (bool(rel) and not any(x.startswith(".") for x in rel.split("/"))
                                         and not n.endswith((".sh", "rc")))
    if cat == "history":
        rel = p[len(HOME) + 1:] if under(p, HOME) else ""
        return under(p, CFG + "/file-history") or (bool(rel) and not any(x.startswith(".") for x in rel.split("/")) and (
            n == "index.json" or (os.path.basename(d) == "v" and bool(STORED.fullmatch(n)))))
    if cat == "system":
        if d == "/etc/systemd/system":
            return n.startswith(ROOT_UNITS) and n.endswith((".service", ".timer", ".path"))
        return d in ("/usr/local/lib/backupmanager", "/usr/local/lib/rclone-tui") and (
            n.endswith(".sh") or (n.startswith("backupmanager-drill-") and n.endswith(".py")) or
            (n.startswith("rclone-sync-") and n.endswith(SYNC_LISTS)))
    return cat == "reference"
def npath(f): return os.path.normpath(real(f["path"])) if real(f["path"]).startswith("/") else real(f["path"])
if cmd == "info":
    st = state()
    print(f"Made {man.get('created','?')} on {man.get('hostname','?')} (user {man.get('user','?')}, home {man.get('home','?')}), backupmanager {man.get('app_version','?')}")
    print(f"{len(man['files'])} files. Jobs: {len(st.get('restic_jobs',[]))} restic, {len(st.get('backup_jobs',[]))} borg/kopia/tar, "
          f"{len(st.get('backrest_jobs',[]))} Backrest plans, {len(st.get('syncs',[]))} syncs, {len(st.get('mounts',[]))} mounts, "
          f"{len(st.get('snapshot_jobs',[]))} snapshot schedules")
elif cmd == "files":   # member \t real path \t mode \t root \t category  (only places a config backup may write)
    for f in man["files"]:
        p = npath(f)
        if not allowed(f.get("cat", ""), p):
            print(f"  refused (not a place a config backup writes to): {f['path']}", file=sys.stderr)
            continue
        # (what the archive says is checked, not trusted: its member inside files/, its contents as recorded, only
        # permission bits, root only for root's own job files and Backrest's private folder)
        m = f.get("member")
        if not isinstance(m, str) or not m.startswith("files/") or ".." in m.split("/") or any(c in m for c in "\t\n"):
            print(f"  refused (a damaged entry): {f['path']}", file=sys.stderr)
            continue
        import hashlib
        try:
            ok_sum = hashlib.sha256(open(os.path.join(X, m), "rb").read()).hexdigest() == f.get("sha256")
        except OSError:
            ok_sum = False
        if not ok_sum:
            print(f"  refused (its contents changed since the backup was made): {f['path']}", file=sys.stderr)
            continue
        if f.get("cat") == "sshkeys" and not SSHKEY.match(open(os.path.join(X, m), "rb").read()):
            print(f"  refused (not an SSH key): {f['path']}", file=sys.stderr)
            continue
        mode = f.get("mode") if isinstance(f.get("mode"), int) and not isinstance(f.get("mode"), bool) else 0o600
        if f.get("cat") in ("sshkeys", "history", "rclone"):   # (a key or an old version is never a program)
            mode &= 0o666
        root = f.get("root") is True and (f.get("cat") == "system" or (
            f.get("cat") == "secrets" and p.startswith("/etc/backupmanager/backrest/")))
        # (a kept version is named after its contents: one that's whole here is never replaced by a copy without its login)
        n, whole = os.path.basename(p), False
        if STORED.fullmatch(n) and os.path.basename(os.path.dirname(p)) == "v":
            try: whole = hashlib.sha256(open(p, "rb").read()).hexdigest()[:10] == n.split("-")[2]
            except OSError: pass
        if whole: continue
        print("\t".join([m, p, oct((mode & 0o777) or 0o600)[2:], "1" if root else "0", f.get("cat","")]))
elif cmd == "needapp":   # services that run the app's own program, which is never in a config backup
    for f in man["files"]:
        if f["path"].endswith(".service") and f.get("cat") != "reference" and allowed(f.get("cat", ""), npath(f)):
            try: t = open(os.path.join(X, f["member"]), "rb").read()
            except OSError: continue
            if b"/.config/backupmanager/bin/backupmanager.py" in t: print(os.path.basename(f["path"])[:-8])
elif cmd in ("now", "keep"):   # now: the settings as they are here are the ones to go by (the archive's: kept beside). keep CURRENT: jobs made here since that backup
    # stay in the settings that go back → what to say about it
    f = next((f for f in man["files"] if f["path"].endswith("/backupmanager/state.json")), None)
    if not f: sys.exit(cmd == "now")
    p = os.path.join(X, f["member"]); W = os.path.dirname(os.path.abspath(X))
    if cmd == "now":
        then = remap(open(p, "rb").read(), os.fsencode(man.get("home") or HOME), os.fsencode(HOME)); now = json.load(open(CFG + "/state.json"))
        if not isinstance(now, dict) or not isinstance(json.loads(then), dict): sys.exit(1)
        with open(W + "/state-then.json", "wb") as fh: fh.write(then)
        with open(p, "w") as fh: json.dump(now, fh)
        sys.exit(0)
    d = json.load(open(p)); o = json.load(open(sys.argv[3]))
    if not isinstance(d, dict) or not isinstance(o, dict): sys.exit(0)
    # (the list of the app's own restore: cfgbak_keep_newer_jobs)
    kept, other, keys = [], [], []
    for k, ident in (("restic_jobs", ("name",)), ("backup_jobs", ("engine", "name")), ("backrest_jobs", ("name",)), ("syncs", ("id",)), ("mounts", ("name",)),
                     ("snapshot_jobs", ("fs", "name")), ("replications", ("name",)), ("pbs_jobs", ("name",)), ("cfgbak_jobs", ("name",))):
        rows = d.get(k) if isinstance(d.get(k), list) else []
        have = {tuple(j.get(i) for i in ident): j for j in rows if isinstance(j, dict)}
        for j in o.get(k) if isinstance(o.get(k), list) else []:
            if not isinstance(j, dict): continue
            x, name = have.get(tuple(j.get(i) for i in ident)), str(j.get("label") or j.get("plan_id") or j.get("name") or j.get("id"))
            if x is None:
                rows.append(j); kept.append(name)
                if k in ("restic_jobs", "backup_jobs", "backrest_jobs", "syncs"):
                    keys.append({"restic_jobs": "restic", "backrest_jobs": "backrest", "syncs": "sync"}.get(k) or j.get("engine", "borg"))
                    keys[-1] += ":" + str(j.get("id") if k == "syncs" else j.get("name"))
            elif differs(x, j, ("source", "sources", "dest", "repo", "uri", "paths", "schedule", "trigger", "mode", "excludes", "skip", "keep_last", "extra_repos")):
                other.append(name)
        if rows: d[k] = rows
    with open(p, "w") as fh: json.dump(d, fh, indent=2)
    with open(W + "/newer.json", "w") as fh: json.dump(keys, fh)
    if kept: print("Kept, because they were made after this backup (remove the ones you don't want in the app): " + ", ".join(kept))
    if other: print("Changed here since this backup, and as they were in it again (the settings as you had them: state.json.before-restore-*): " + ", ".join(other))
elif cmd == "rebuilt":   # root job scripts this backup didn't copy (made from the settings again)
    for f in man.get("rebuilt") or []:
        print(f.get("path", ""))
elif cmd == "rootjobs":   # which kinds of jobs root runs (they need root's own copies made again)
    st = state()
    kinds = [w for w, on in (("replication", st.get("replications")), ("Backrest plans", st.get("backrest_jobs")),
                              ("root-scheduled syncs", [s for s in st.get("syncs", []) if s.get("trigger") == "cron-root"]),
                              ("snapshot schedules", st.get("snapshot_jobs"))) if on]
    print(", ".join(kinds))
elif cmd == "units":   # unit \t system? \t enabled-state
    for f in man["files"]:   # (only units of files the allow-list lets back in)
        if f.get("unit") and f.get("cat") != "reference" and allowed(f.get("cat", ""), npath(f)):
            print("\t".join([f["unit"], "1" if f.get("root") else "0", f.get("enabled") or ""]))
elif cmd == "oldhome":
    print(man.get("home",""))
elif cmd == "remap":   # FILE: the old home folder in it becomes this one
    p = sys.argv[3]; data = open(p, "rb").read()
    new = remap(data, os.fsencode(man["home"]), os.fsencode(HOME))
    if new != data:
        with open(p, "wb") as fh: fh.write(new)
elif cmd in ("fstab", "ready", "keeps"):   # OLD CURRENT WORK → what to do with each line that isn't in CURRENT \x20 its mount point as written \x20 the line
    # add: now. later: it would cover what's in use until the next start. home, system: never added on its own. away: its drive isn't here
    # ready HOW LINE MOUNT-POINT… → yes: nothing it needs is on one of these (they couldn't be mounted); later: and it's there
    # keeps LINE → yes: it can't stop a start of this computer, also when it can't be mounted
    def plain(x): return re.sub(rb"\\(040|011|012|134)", lambda m: bytes([int(m.group(1), 8)]), x)
    def rows(p):
        try: L = open(p, "rb").read().split(b"\n")
        except FileNotFoundError: return
        for ln in L:
            f = ln.split()
            if len(f) > 2 and not f[0].startswith(b"#"): yield ln.strip(), f, os.path.normpath(os.fsdecode(plain(f[1])))
    def here(spec):      # (udev writes a space in a label as \x20)
        k, _, v = spec.partition(b"=")
        d = {b"UUID": "uuid", b"LABEL": "label", b"PARTUUID": "partuuid", b"PARTLABEL": "partlabel"}.get(k)
        if not d: return not spec.startswith(b"/dev/") or os.path.exists(plain(spec))
        try: names = os.listdir(b"/dev/disk/by-" + d.encode())
        except OSError: return False
        return plain(v.strip(b'"')) in [re.sub(rb"\\x([0-9a-fA-F]{2})", lambda m: bytes([int(m.group(1), 16)]), n) for n in names]
    def covers(mp, paths): return any(under(b, a) for a in (mp, os.path.realpath(mp)) for p in paths for b in (p, os.path.realpath(p)))
    def parts(spec):      # the folders or image a bind mount, loop file or mergerfs pool (/mnt/a=RW:/mnt/disk*) is made of
        spec = plain(spec)
        return [os.path.normpath(os.fsdecode(re.sub(rb"=[^=/]*$", b"", x))) for x in spec.split(b":") if x] if spec.startswith(b"/") and not spec.startswith((b"//", b"/dev/")) else []
    def leans(spec, mps):      # is some of that on one of these mount points? (/mnt/disk* is on /mnt/disk2)
        import fnmatch
        for x in parts(spec):
            a = x.split("/")
            for m in mps:
                b = m.split("/")
                if len(a) >= len(b) and all(p == q or fnmatch.fnmatchcase(p, q) for p, q in zip(b, a)): return True
        return False
    def net(f):      # (systemd's own list: these belong to remote-fs.target, which never stops a start)
        return re.sub(rb"^fuse\.", b"", f[2]) in (b"afs", b"ceph", b"cifs", b"smb3", b"smbfs", b"sshfs", b"ncpfs", b"ncp", b"nfs", b"nfs4", b"gfs", b"gfs2", b"glusterfs",
                                                 b"pvfs2", b"ocfs2", b"lustre", b"davfs") or (len(f) > 3 and b"_netdev" in f[3].split(b","))
    if cmd != "fstab":
        f = os.fsencode(sys.argv[4 if cmd == "ready" else 3]).split()
        if cmd == "keeps": ok = net(f) or (len(f) > 3 and bool({b"nofail", b"noauto", b"x-systemd.automount"} & set(f[3].split(b","))))
        else:
            ok = not leans(f[0], sys.argv[5:])
            if ok and sys.argv[3] == "later" and not net(f):
                import glob, shutil, subprocess
                if f[2] == b"zfs": ok = bool(shutil.which("zfs")) and subprocess.call(["zfs", "list", "-H", plain(f[0])], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL) == 0
                elif parts(f[0]): ok = all(os.path.exists(x) or glob.glob(x) for x in parts(f[0]))
                else: ok = here(f[0]) and (f[0].startswith(b"/dev/") or b"=" in f[0] or f[2] in (b"tmpfs", b"ramfs", b"devtmpfs"))
        if ok: print("yes")
        sys.exit(0)
    have = {mp for _, _, mp in rows(sys.argv[4])}
    todo = []
    for ln, f, mp in rows(sys.argv[3]):
        if not mp.startswith("/") or mp in ("/", "/boot", "/boot/efi", "/efi") or f[2] == b"swap" or mp in have: continue
        if not here(f[0]): how = "away"
        elif covers(mp, [HOME + x for x in ("/.config/backupmanager", "/.config/systemd/user", "/.config/rclone", "/.ssh", "/scripts")]): how = "home"
        elif covers(mp, ["/usr/bin", "/usr/local/lib/backupmanager", "/etc/systemd/system", "/etc/backupmanager", "/var/lib/backupmanager"]): how = "system"
        elif not os.path.ismount(mp) and (covers(mp, [sys.argv[5]]) or mp in ("/tmp", "/var/tmp", "/var/log", "/var/cache", "/run", "/run/lock", "/dev", "/dev/shm")): how = "later"
        else: how = "add"
        todo.append([how, f, mp, ln])
    # (made of what's on a drive that isn't here: as little here as that drive — a bind mount of a folder, a pool of disks)
    more = True
    while more:
        gone = [mp for how, _, mp, _ in todo if how == "away" and not os.path.ismount(mp)]
        more = [x for x in todo if x[0] in ("add", "later") and leans(x[1][0], gone)]
        for x in more: x[0] = "away"
    # (what a line is made of, and the folder it's in, are mounted before it)
    while todo:
        x = next((x for x in todo if not any(y is not x and (leans(x[1][0], [y[2]]) or (under(x[2], y[2]) and x[2] != y[2])) for y in todo)), todo[0])
        todo.remove(x)
        sys.stdout.buffer.write(x[0].encode() + b" " + x[1][1] + b" " + x[3] + b"\n")
elif cmd == "tools":
    st = state(); names = {os.path.basename(f["path"]) for f in man["files"]}
    need = set()
    if any(n == "rclone.conf" for n in names) or st.get("mounts") or st.get("syncs"): need.add("rclone")
    if st.get("restic_jobs") or st.get("backrest_jobs"): need.add("restic")
    eng = {j.get("engine","borg") for j in st.get("backup_jobs",[])}
    need |= eng & {"borg", "kopia"}
    if st.get("mounts"): need.add("fuse")
    if any(s.get("tool") == "rsync" for s in st.get("syncs",[])): need.add("rsync")
    # (a live sync without it stops at once, every few minutes, for ever)
    if any(s.get("trigger") == "realtime" for s in st.get("syncs",[])): need.add("inotifywait")
    tars = [j for j in st.get("backup_jobs",[]) if j.get("engine") == "tar"]
    if any(j.get("compression", "zstd") == "zstd" for j in tars): need.add("zstd")
    if any(j.get("password_file") for j in tars): need.add("gpg")
    print(" ".join(sorted(need)))
elif cmd == "twoway":   # any two-way sync (they need rclone 1.66+)
    print("yes" if any(s.get("mode") == "bisync" for s in state().get("syncs", [])) else "")
elif cmd == "mountpoints":
    for m in state().get("mounts", []):
        if m.get("mount_point"): print(real(m["mount_point"]) if m["mount_point"].startswith("~") else m["mount_point"])
PY
H() { python3 "$WORK/h.py" "$X" "$@"; }
cat > "$WORK/d.py" <<'PY'
# What each job's folders look like now, next to its newest copy: whole → the job goes on; something missing → it can be brought back
# from that copy; nothing to tell by → it stays paused. Nothing in here replaces or deletes a file of yours (but "whole", typed first).
import sys
KX, KC, KARG = sys.argv[1], sys.argv[2], sys.argv[3:]
sys.argv = [sys.argv[0], KX, "none"]
import hashlib, io, os
exec(compile(open(os.path.join(os.path.dirname(os.path.abspath(KX)), "h.py")).read(), "h.py", "exec"))
import calendar, contextlib, fnmatch, subprocess, tempfile, threading, time
sys.stdout = io.TextIOWrapper(sys.stdout.buffer, encoding="utf-8", errors="replace", line_buffering=True)     # (a file name may hold any bytes)
W = os.path.dirname(os.path.abspath(KX))
OLD = man.get("home") or HOME
SUDO = [] if os.geteuid() == 0 else ["sudo"]
st = state()
LEFT = (".sync", ".backupmanager-crumb.json")
SKIP = ["*.tmp", "*.part", "*.partial", "*~", "~$*", ".~lock.*#", ".*.sw[po]", ".#*", "*.crdownload", ".goutputstream-*", *LEFT,
        ".backupmanager-kept", ".rsync-partial", ".bm-restoring-*", "lost+found"]
def was(p): return OLD + p[len(HOME):] if OLD != HOME and under(p, HOME) else p     # (its name in backups made under another user name)
def saved(p):   # a settings file: where it belongs, else (a dry run) the copy in the archive
    if os.path.exists(p): return p
    for f in man["files"]:
        if npath(f) == p and os.path.isfile(os.path.join(KX, f["member"])): return os.path.join(KX, f["member"])
    return p
def local(p): return p.startswith("/")
class No(Exception): pass
# ----- a restore that's cut off (or a full disk) leaves files that are there and not whole: each restore notes what it brings before it starts, and
# the note only goes when the tool ended well. Which are half: changed while it ran. What you changed since is yours
NOTES = CFG + "/restoring"
HALF = """import json,os,stat,sys
def zeros(p):      # empty, or nothing but zeros: what a power cut leaves of a file. Nobody writes one
    try:
        with open(p,'rb') as f:
            while 1:
                b=f.read(1<<20)
                if b.strip(b'\\0'): return False
                if not b: return True
    except OSError: return False
def see(p):      # o: begun by it. t: begun by it, or yours - it was touched since. n: yours, written since
    if p.startswith(n['skip']) or '.before-restore-' in os.path.basename(p): return      # (its notes, and what was kept beside)
    q=p
    while ok and len(q)>1:
        if q in ok: return
        q=os.path.dirname(q)
    try: s=os.lstat(p)
    except OSError: return
    m,c=s.st_mtime,s.st_ctime
    if not stat.S_ISREG(s.st_mode): return
    # (FAT and exFAT keep no change time: after a restart it's the file's own date, and that may be hours off)
    if n['fat']: c,late=m,hi+86400
    else:
        late=hi+600      # (a slow disk, busy with the restore, may have kept the last beats waiting)
        if c<lo-120: return
    # (a size and a date prove nothing after a power cut. Only what was on the disk for certain while it ran is done: all there, as this tool
    # dates a file last, and written out since)
    if n['stamps'] and not n['fat'] and not n['torn'] and m<lo-2 and c<n['safe']: return
    if m>late and c>hi+10: k='t' if n['torn'] or zeros(p) else 'n'
    elif n['torn'] or c>hi+10 or c<lo-120: k='t'
    else: k='o'
    sys.stdout.buffer.write(k.encode()+os.fsencode(p)+b'\\0')
for n in json.loads(sys.stdin.buffer.read()):
    ok,lo,hi=set(n['ok']),n['lo'],n['hi']
    for x in [''] if n['names'] is None else n['names']:
        p=os.path.join(n['dir'],x) if x else n['dir']
        if os.path.isdir(p) and not os.path.islink(p):
            for d,_,fs in os.walk(p):
                for f in fs: see(os.path.join(d,f))
        else: see(p)"""
def notes():
    out = []
    for f in sorted(os.listdir(NOTES)) if os.path.isdir(NOTES) else []:
        if not f.endswith(".json"): continue
        try: n = json.load(open(f"{NOTES}/{f}")); n["dir"], n["names"], n["ok"], n["root"], n["stamps"], n["key"]
        except FileNotFoundError: continue
        except (OSError, ValueError, KeyError, TypeError):      # (never as if there was none)
            raise No(f"{NOTES}/{f} can't be read. It said which files a restore that didn't finish may have left half. Look through your folders, then delete it")
        n.update(file=f"{NOTES}/{f[:-5]}", torn=False, skip=os.path.realpath(NOTES) + "/", safe=0, fat=n.get("fat", False))
        try: n["lo"], n["hi"] = [float(x) for x in open(n["file"] + ".beat").read().split()]
        except (OSError, ValueError): n.update(lo=0, hi=time.time(), torn=True)
        try: n["safe"] = float(open(n["file"] + ".safe").read())
        except (OSError, ValueError): pass
        out.append(n)
    return out
def alive(f):      # is the run that wrote this note still at it? (by what it runs: after a restart another program has its number)
    try: return b"/d.py\0" in open(f"/proc/{f.split('-')[-1]}/cmdline", "rb").read()
    except OSError: return False
def halves(N=None):      # path → o, t or n
    got = {}
    N = notes() if N is None else N
    for root in (False, True):
        L = [n for n in N if bool(n["root"]) == root]
        for x in py(HALF, root=root, data=json.dumps(L).encode()).split(b"\0") if L else []:
            k, p = x[:1].decode(), os.fsdecode(x[1:])
            if x and "otn".index(k) <= "otn".index(got.get(p, "n")): got[p] = k
    return got
def sync_dir(d):
    fd = os.open(d, os.O_RDONLY)
    try: os.fsync(fd)
    finally: os.close(fd)
def put_whole(f, text):      # (on the disk, then under its name: never half a file)
    with open(f + ".tmp", "w") as fh: fh.write(text); fh.flush(); os.fsync(fh.fileno())
    os.replace(f + ".tmp", f); sync_dir(os.path.dirname(f))
def write_note(f, n): put_whole(f + ".json", json.dumps({k: n[k] for k in ("key", "dir", "names", "root", "stamps", "ok", "fat", "dirs") if k in n}))
FAR = r"(nfs4?|cifs|smb3|smbfs|9p|ceph|autofs|proc|sysfs|tmpfs|devtmpfs|ramfs|squashfs|iso9660|cgroup2?|devpts|overlay|mqueue|debugfs|tracefs|securityfs|bpf|pstore|efivarfs|configfs|hugetlbfs|binfmt_misc|fusectl|nsfs|fuse|fuse\..*)$"
def disks(p):      # its filesystem, and those of this computer mounted inside it. A pool or an encrypted folder (FUSE) passes nothing on to its disks: then all of them
    try:
        L = [x.split() for x in open("/proc/self/mountinfo", "rb")]
        M = [(os.fsdecode(re.sub(rb"\\([0-7]{3})", lambda m: bytes([int(m.group(1), 8)]), x[4])), x[x.index(b"-") + 1].decode()) for x in L]
    except (OSError, ValueError, IndexError): return [p]
    b = os.path.realpath(p); t = max(((len(m), i, t) for i, (m, t) in enumerate(M) if under(b, m)), default=(0, 0, ""))[2]
    if re.match(r"fuse(\..*)?$", t) and not re.search(r"sshfs|rclone|s3fs|gcsfuse|goofys|ftpfs|davfs|gvfsd|gluster|ceph", t): return [p] + [m for m, t in M if not re.match(FAR, t)]
    return [p] + [m for m, t in M if m != b and under(m, b) and not re.match(FAR, t)]
def on_disk(p, root):      # brought back is said when it's on the disk: a power cut a few seconds later left files of zeros, and no note of them
    q = p
    while len(q) > 1 and not os.path.lexists(q): q = os.path.dirname(q)
    for d in disks(q):
        r = subprocess.Popen((SUDO if root else []) + ["env", "LC_ALL=C", "sync", "-f", d], stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.PIPE)
        try: e = r.communicate(timeout=3600)[1].decode(errors="replace").strip()
        except subprocess.TimeoutExpired: raise No(f"the files are back, but the disk of {d} didn't have them all after an hour")      # (what waits for a disk can't be ended)
        if not r.returncode: continue
        if any(x in e.lower() for x in ("input/output", "no space", "quota")): raise No(f"the files are back, but the disk of {d} refused them: {e[-200:]}")
        os.sync()      # (a sync that can't do one filesystem)
def drop_note(f):      # (gone for good: one that came back after a power cut would have the files brought again)
    for x in (".json", ".beat", ".safe", ".tmp", ".json.tmp", ".safe.tmp"):
        try: os.unlink(f + x)
        except OSError: pass
    try: sync_dir(NOTES)
    except OSError: pass
class noted:      # with noted(…): the tool runs, and brings these names (None: everything)
    def __init__(s, key, to, names, root, stamps, dirs=None):
        s.n = {"key": key, "dir": os.path.realpath(to), "names": names, "root": root, "stamps": stamps, "ok": [], "dirs": dirs or {}}
        s.done = [os.path.join(s.n["dir"], x) for x in names] if names is not None else [s.n["dir"]]
        s.n["fat"] = subprocess.run([*(SUDO if root else []), "stat", "-f", "-c", "%T", to], stdout=subprocess.PIPE, stderr=subprocess.DEVNULL).stdout.strip() in (b"msdos", b"vfat", b"exfat", b"fat")
        s.f, s.stop, s.lo, s.hi = f"{NOTES}/{time.time_ns()}-{os.getpid()}", threading.Event(), time.time(), time.time()
        s.safe, s.bad, s.off = 0, None, time.time() - time.monotonic()
    def beat(s):      # (written over in place: that needs no room on a full disk. lo, hi: a clock that's put right meanwhile)
        s.lo, s.hi = min(s.lo, time.time()), max(s.hi, time.time())
        os.pwrite(s.fd, b"%018.6f %018.6f\n" % (s.lo, s.hi), 0); os.fdatasync(s.fd)
    def set_back(s):      # (the clock went back: what's written from now on would look older than what's on the disk)
        off, was_ = time.time() - time.monotonic(), s.off; s.off = off
        if off > was_ - 2: return False
        s.safe = 0; put_whole(s.f + ".safe", "0"); return True
    def __enter__(s):
        try:
            os.makedirs(NOTES, 0o700, exist_ok=True); sync_dir(CFG)
            s.fd = os.open(s.f + ".beat", os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
            s.beat(); write_note(s.f, s.n)
        except OSError as e:
            drop_note(s.f); raise No(f"can't write down what's being brought back in {NOTES} ({e.strerror or e}): nothing was brought")
        def go():
            while not s.stop.wait(5):
                try: s.beat(); s.set_back()
                except OSError: pass
        def flushes():      # (now and then, so that a big restore that's cut off doesn't begin at its first file again)
            every = wait = float(os.environ.get("KIT_FLUSH_EVERY", 60))
            while not s.stop.wait(wait):
                t = time.time()
                try:
                    on_disk(s.n["dir"], s.n["root"])
                    if not s.set_back(): s.safe = t - 5; put_whole(s.f + ".safe", repr(s.safe))
                except No as e: s.bad = e; return      # (a disk says it once: kept for the end)
                except OSError: pass
                wait = max(every, 2 * (time.time() - t))
        s.t = [threading.Thread(target=x, daemon=True) for x in ((go, flushes) if s.n["stamps"] else (go,))]
        for t in s.t: t.start()
        return s
    def back(s):      # the folders that were there: as they were
        if s.n["dirs"]: py(BACK, root=s.n["root"], data=json.dumps(s.n["dirs"]).encode())
    def __exit__(s, typ, *_):
        refused = None
        if typ is None:
            try:
                if s.bad: raise s.bad
                on_disk(s.n["dir"], s.n["root"])
            except No as e: refused = e
        s.stop.set()
        for t in s.t: t.join()
        try: s.beat()
        except OSError: pass
        os.close(s.fd)
        refused = refused or (s.bad if typ is None else None)
        if refused: raise refused      # (its note stays)
        if typ is None:
            drop_note(s.f)
            for n in notes():      # (an earlier note is done when nothing it left half is still like that - where that can be seen: not on a drive that's away)
                if not (under(n["dir"], s.n["dir"]) or under(s.n["dir"], n["dir"])) or away(n["dir"]): continue
                n["ok"] = sorted({*n["ok"], *s.done})
                if not any(k != "n" for k in halves([n]).values()) and not alive(n["file"]): drop_note(n["file"])
                else: write_note(n["file"], n)
        elif issubclass(typ, (No, OSError)) and not s.bad and not halves([dict(s.n, lo=s.lo, hi=s.hi, torn=False, skip=NOTES + "/", safe=s.safe)]): drop_note(s.f)      # (nothing was begun)
        elif s.n["dirs"]:      # (they're put back already)
            try: write_note(s.f, dict(s.n, dirs={}))
            except OSError: pass
# ----- bringing one file back, restic (and Kopia, everywhere) gives the folders around it the owner and permissions of the backup: one you closed since was open
# again, and as root /home/you got the old computer's user number. → the folders that are there: the job's and those around what's missing ("1"), and all above it
KEEP = """import json,os,stat,sys
to,out=os.fsencode(sys.argv[1]),{}
def add(p):
    try: s=os.lstat(p)
    except OSError: return
    if stat.S_ISDIR(s.st_mode): out[p]=[s.st_ino,s.st_uid,s.st_gid,stat.S_IMODE(s.st_mode)]
seen=set()
for x in sys.stdin.buffer.read().split(b'\\0') if sys.argv[2]=='1' else []:
    p=os.path.join(to,x) if x else to
    while len(p)>=len(to) and p not in seen: seen.add(p); add(p); p=os.path.dirname(p)
p=to
while len(p)>1: p=os.path.dirname(p); add(p)
print(json.dumps({os.fsdecode(k):v for k,v in out.items()}))"""
BACK = """import json,os,stat,sys
for p,(ino,u,g,m) in sorted(json.load(sys.stdin).items(),key=lambda x:len(x[0])):
    try: fd=os.open(os.fsencode(p),os.O_PATH|os.O_DIRECTORY|os.O_NOFOLLOW)
    except OSError: continue
    q='/proc/self/fd/%d'%fd; s=os.fstat(fd)
    if s.st_ino==ino:
        if (s.st_uid,s.st_gid)!=(u,g) and os.geteuid()==0: os.chown(q,u,g)
        if stat.S_IMODE(os.fstat(fd).st_mode)!=m: os.chmod(q,m)
    os.close(fd)"""
def dirs_back():      # (what a restore that was cut off in between had no time for)
    for x in os.listdir(NOTES) if os.path.isdir(NOTES) else []:      # (cut off before its note was there: it had brought nothing yet)
        m = re.fullmatch(r"(\d+-\d+)\.(beat|json\.tmp)", x)
        if m and not os.path.exists(f"{NOTES}/{m[1]}.json") and not alive(m[1]): drop_note(f"{NOTES}/{m[1]}")
    for n in notes():
        if n.get("dirs") and not alive(n["file"]):
            py(BACK, root=n["root"], data=json.dumps(n["dirs"]).encode()); write_note(n["file"], dict(n, dirs={}))
# ----- while files come back, nothing may back up or mirror folders they're in: the .sync marker of each is put away, and no job runs without it - not from its
# timer after a power cut, and not from the app either. It comes back when nothing is half any more
HELD = NOTES + "/held"
def touching(to):      # the jobs that read or write there → (key, the folder)
    b = os.path.realpath(to)
    for k, kind, j in jobs():
        F = [e["to"] for e in places(kind, j)] if kind == "backrest" else sources(j) if kind != "sync" else [real(x) for x in [j["source"], *sync_dests(j)]]
        for p in F:
            if local(p) and (under(os.path.realpath(p), b) or under(b, os.path.realpath(p))): yield k, p.rstrip("/") or "/"
def hold(to):
    for p in dict.fromkeys(p for k, p in touching(to) if not k.startswith("backrest:")):
        f = p.rstrip("/") + "/.sync"
        if not os.path.isfile(f) or os.path.islink(f): continue
        try:
            body = call(["cat", "--", f], root=not os.access(f, os.R_OK)).decode(errors="surrogateescape")
            os.makedirs(HELD, 0o700, exist_ok=True)
            put_whole(f"{HELD}/{hashlib.sha256(os.fsencode(p)).hexdigest()[:16]}.json", json.dumps([p, body]))
            sync_dir(NOTES); call(["rm", "-f", "--", f], root=not os.access(p, os.W_OK)); sync_dir(p)
        except PermissionError: pass
        except (No, OSError) as e: raise No(f"{f} can't be put away for the time of the restore ({e}): nothing was brought")
def release():
    for x in sorted(os.listdir(HELD)) if os.path.isdir(HELD) else []:
        try: p, body = json.load(open(f"{HELD}/{x}"))
        except (OSError, ValueError): continue
        b, f = os.path.realpath(p), p.rstrip("/") + "/.sync"
        if any(under(n["dir"], b) or under(b, n["dir"]) for n in notes()) or not os.path.isdir(p): continue
        if not os.path.lexists(f): call(["sh", "-c", 'cat > "$1"', "sh", f], root=not os.access(p, os.W_OK), data=body.encode(errors="surrogateescape"))
        on_disk(f, not os.access(p, os.W_OK)); os.unlink(f"{HELD}/{x}")
    if os.path.isdir(HELD) and not os.listdir(HELD): os.rmdir(HELD)
# ----- root writes through a link: one that stands where the backup has a folder, put there by anything that runs as you, aims root's writes somewhere else
LINKS = """import os,sys
b=os.fsencode(sys.argv[1]).rstrip(b'/'); seen=set()
for x in sys.stdin.buffer.read().split(b'\\0'):
    p=os.path.join(b,x)
    if sys.argv[2]!='1': p=os.path.dirname(p)
    while len(p)>len(b) and p not in seen:
        seen.add(p)
        if os.path.islink(p): sys.stdout.buffer.write(p+b' is a link to '+os.path.realpath(p)+b'\\0')
        p=os.path.dirname(p)"""
def careful(to, names, whole=False, top=True):
    if os.environ.get("KIT_LINKS") == "1": return
    L = [os.fsdecode(x) for x in py(LINKS, to, "1" if whole else "0", root=True, data=b"\0".join(os.fsencode(x) for x in names)).split(b"\0") if x]
    at = os.path.realpath(to)
    if top and at != os.path.normpath(to): L.insert(0, f"{to} leads to {at}")
    if L: raise No("nothing was brought back: root would write through links, to where they lead: " + "; ".join(L[:10]) + (f"; and {len(L) - 10} more" if len(L) > 10 else ""))
def covered(p, base, names):      # is this path one of these names in base, or in one of them?
    if not under(p, base): return False
    r = p[len(base.rstrip("/")) + 1:]
    while r and r not in names: r = os.path.dirname(r)
    return bool(r)
def call(argv, pre="", root=False, data=None, ok=(0,), cwd=None):
    # (the names as arguments of their own, never inside one long command text: that may hold 128 KB)
    full = (SUDO if root else []) + ["bash", "-c", pre + (f"cd {shlex.quote(cwd)} && " if cwd else "") + 'exec "$@"', "kit", *argv]
    r = subprocess.run(full, input=data, stdout=subprocess.PIPE, stderr=subprocess.PIPE)
    if r.returncode not in ok:
        L = [x for x in (r.stderr or r.stdout).decode(errors="replace").splitlines() if x.strip()]
        raise No(L[-1].strip()[:300] if L else f"exit code {r.returncode}")
    return r.stdout
def py(code, *a, **k): return call([sys.executable or "python3", "-I", "-c", code, *a], **k)
def lit(p): return "".join("\\" + c if c in "*?[]\\" else c for c in p)
def batches(args_of, items, size=400000):      # (as many at a time as one command may hold)
    out, n = [], 0
    for x in items:
        a = args_of(x); c = sum(len(os.fsencode(y)) + 9 for y in a)
        if out and n + c > size:
            yield out
            out, n = [], 0
        out += a; n += c
    if out: yield out
def moment(t):   # 2026-12-16T10:01:02.123+09:00 → seconds: two computers' clocks may be in two time zones
    m = re.match(r"(\d{4})-(\d\d)-(\d\d)[T _](\d\d)[:-](\d\d)[:-](\d\d)(?:\.\d+)?\s*(Z|[+-]\d\d:?\d\d)?", t or "")
    if not m: return 0
    n = tuple(int(x) for x in m.groups()[:6]); z = m.group(7)
    if not z:
        try: return time.mktime(n + (0, 0, -1))
        except (OverflowError, ValueError): return 0
    return calendar.timegm(n) - (0 if z == "Z" else (1 if z[0] == "+" else -1) * (int(z[1:3]) * 3600 + int(z[-2:]) * 60))
def newest_first(L):   # [(id, moment, more…)] — one dated ahead of now (a wrong clock) comes after the others
    now = time.time() + 86400
    return sorted(L, key=lambda x: (x[1] > now, -x[1]))
def shown(t): return time.strftime("%Y-%m-%d %H:%M", time.localtime(t)) if t else "?"

# ----- backups: snapshots (newest first), the files in one, and bringing chosen ones back -----
class Restic:
    note, root, flags, stamps, tops, newest = "", False, [], False, (), 0
    def __init__(s, j, n):
        r = ([{"repo": j["repo"], "password_file": j.get("password_file"), "env_file": j.get("env_file", "")}] + list(j.get("extra_repos") or []))[n - 1]
        tag = j.get("tag") or j["name"]
        s.tag = tag if n == 1 or r.get("mode") == "copy" else (r.get("tag") or j["name"])
        s.host = (j.get("host") if n == 1 or r.get("mode") == "copy" else r.get("host")) or man.get("hostname") or ""
        q, repo = shlex.quote, real(r["repo"])
        s.pre = (f"set -a; . {q(saved(real(r['env_file'])))}; set +a; " if r.get("env_file") else "") + \
            f"export RESTIC_PASSWORD_FILE={q(saved(real(r.get('password_file') or '~/.config/backupmanager/restic-secrets/' + j['name'] + '.pass')))}; "
        # (the login file sets the address WITH the login on purpose: then that one is used)
        s.pre += f'[ -n "${{RESTIC_REPOSITORY:-}}" ] || export RESTIC_REPOSITORY={q(repo)}; ' if r.get("env_file") else \
            f"unset RESTIC_REPOSITORY; export RESTIC_REPOSITORY_FILE={q(uri_file(repo, 'r-%s-%d' % (slugged(j['name']), n)))}; " if no_login(repo) != repo else f"export RESTIC_REPOSITORY={q(repo)}; "
    def snaps(s, src, frm):
        a = ["restic", *s.flags, "snapshots", "--json", "--tag", s.tag] + (["--host", s.host] if s.host else [])
        L = json.loads(call(a, s.pre, s.root) or b"[]") or []
        new = newest_first([(x["id"], moment(x["time"])) for x in L])[:1]      # (its newest of all, whatever it holds)
        s.newest, s.tops = new[0][1] if new else 0, next((x.get("paths") or [] for x in L if new and x["id"] == new[0][0]), ())
        L = [x for x in L if any(under(frm, p.rstrip("/") or "/") or under(p, frm.rstrip("/") or "/") for p in x.get("paths") or [frm])]
        return newest_first([(x["id"], moment(x["time"])) for x in L])
    def files(s, sid, frm):
        out, s.links = [], set()
        for ln in call(["restic", *s.flags, "ls", "--json", sid], s.pre, s.root).splitlines():
            try: d = json.loads(ln)
            except ValueError: continue
            if d.get("struct_type") == "node" or d.get("message_type") == "node":
                out.append((d["path"], d.get("type") == "dir", (d.get("mode") or 0) & 0o777))
                if d.get("type") == "symlink": s.links.add(d["path"])
        return out
    def bring(s, sid, frm, to, miss, over):      # (only what's missing is named, so nothing that's there is touched. None: everything. over: what's there is replaced)
        to = os.path.realpath(to)      # (a link here stays: newer restics put a folder in its place)
        v = re.match(rb"restic (\d+)\.(\d+)", call(["restic", "version"], s.pre, s.root))
        if frm == to:
            for b in batches(lambda m: ["--include", lit(frm.rstrip("/") + ("/" + m if m else ""))], miss or [""]):
                call(["restic", *s.flags, "restore", sid, "--target", "/", *b], s.pre, s.root)
        elif v and (int(v.group(1)), int(v.group(2))) >= (0, 16) and os.environ.get("KIT_OLD_RESTIC") != "1":
            for b in batches(lambda m: ["--include", lit("/" + m)] if m else [], miss or [""]) if miss else [[]]:
                call(["restic", *s.flags, "restore", f"{sid}:{frm}", "--target", to, *b], s.pre, s.root)
        else:     # (an older restic only restores whole paths: beside the folder first, then each thing into its place)
            py("import os,re,shutil,sys\nfor n in os.listdir(sys.argv[1]):\n    m=re.fullmatch(r'\\.bm-restoring-(\\d+)',n)\n    try: on=m and b'/d.py\\0' in open('/proc/'+m[1]+'/cmdline','rb').read()\n    except OSError: on=False\n    if m and not on: shutil.rmtree(os.path.join(sys.argv[1],n))", to, root=s.root)    # (one that was cut off)
            t = f"{to}/.bm-restoring-{os.getpid()}"
            call(["mkdir", "-m", "700", t], root=s.root)
            try:
                for b in batches(lambda m: ["--include", lit(frm.rstrip("/") + ("/" + m if m else ""))], miss or [""]):
                    call(["restic", *s.flags, "restore", sid, "--target", t, *b], s.pre, s.root)
                py(MERGE, t + frm, to, "1" if over else "0", root=s.root)
            finally: call(["rm", "-rf", "--", t], root=s.root)
MERGE = """import os,sys
a,b,over=sys.argv[1:4]
def go(x,y):
    for n in os.listdir(x):
        p,q=os.path.join(x,n),os.path.join(y,n)
        if os.path.isdir(p) and not os.path.islink(p) and os.path.isdir(q): go(p,q)
        elif not os.path.lexists(q) or (over=='1' and not (os.path.isdir(q) and not os.path.islink(q))): os.rename(p,q) if not os.path.lexists(q) or not os.path.isdir(p) else None
if os.path.isdir(a): go(a,b)"""
def slugged(x): return re.sub(r"[^A-Za-z0-9._-]", "_", x)
class Backrest(Restic):
    def __init__(s, j, n):
        d = ([j] + list(j.get("merged_plans") or []))[n - 1]
        q = shlex.quote
        sec = f"/etc/backupmanager/backrest/{d['name']}"
        t = [str(x) for x in d.get("tags") or []]
        pt = next((x for x in t if x.startswith("plan:")), t[0] if t else ""); by = next((x for x in t if x.startswith("created-by:")), "")
        s.tag = f"{pt},{by}" if pt and by and "," not in pt + by else pt
        s.host, s.root, s.flags = d.get("host", ""), True, []
        for f in d.get("repo_flags") or []:
            try: s.flags += shlex.split(str(f))
            except ValueError: s.flags.append(str(f))
        # (the settings are a file of the user's, and root runs this: nothing in them may name a program. The app refuses the same)
        # (ssh options that can't: a key in root's own places, a port, keep-alive)
        fine = r"^(-o|--option=)?sftp\.args=(\s*(-i\s*/(root|etc)/(?!\S*\.\.)[\w./-]+|-p\s*\d+|-[46Cq]|-o\s*(ServerAlive(Interval|CountMax)|ConnectTimeout|Port)[ =]\d+|-o\s*(IdentitiesOnly|BatchMode)[ =]yes)(?=\s|$))*\s*$"
        if any(re.search(r"\.(program|command|args)\b|--password-command|--stdin-from-command", f, re.I) and not re.match(fine, f) for f in s.flags) or \
                re.match(r"(rclone:)?(:|[^/:]*,)|sftp:(//)?([^/@]*@)?-", d["uri"]):
            raise No(f"{d['name']}: an option in its settings (repo_flags or its address) would make root run a program, so it isn't opened. Take it out there")
        # (never the config your user can change, only root's own copy of it: a line in it could run a program as root)
        rc = d.get("rclone_conf") or ""
        if rc and not call(["sh", "-c", 'p=$1; while :; do [ "$(stat -Lc %u "$p")" = 0 ] && [ -z "$(find -L "$p" -maxdepth 0 -perm /022)" ] || exit 1; [ "$p" = / ] && break; p=$(dirname "$p"); done; echo yes',
                                "sh", rc], root=True, ok=range(256)): rc = sec + ".rclone.conf"
        s.pre = (f"set -a; [ -f {q(sec + '.env')} ] && . {q(sec + '.env')}; set +a; unset RCLONE_CONFIG RESTIC_PASSWORD RESTIC_PASSWORD_COMMAND RESTIC_REPOSITORY RESTIC_REPOSITORY_FILE RESTIC_CACHE_DIR; "
                 + (f"export RCLONE_CONFIG={q(rc)}; " if rc else "") + f"export RESTIC_PASSWORD_FILE={q(sec + '.pass')}; "
                 + f"if [ -f {q(sec + '.repo')} ]; then export RESTIC_REPOSITORY_FILE={q(sec + '.repo')}; else export RESTIC_REPOSITORY_FILE={q(uri_file(d['uri'], 'c-%s-%d' % (slugged(d['name']), n)))}; fi; ")
class Borg:
    note, root, stamps = "", False, True
    def __init__(s, j, n):
        r = ([{"repo": j["repo"], "tag": j.get("tag", "")}] + list(j.get("extra_repos") or []))[n - 1]
        s.repo, s.name = real(r["repo"]), r.get("tag") or j["name"]
        pf = saved(real(r.get("password_file") or j.get("password_file") or f"~/.config/backupmanager/restic-secrets/{j['name']}.pass"))
        # (a repository without a password asks about itself on a computer it wasn't used on yet)
        s.pre = f"export BORG_PASSCOMMAND={shlex.quote('cat ' + shlex.quote(pf))} BORG_RELOCATED_REPO_ACCESS_IS_OK=yes BORG_UNKNOWN_UNENCRYPTED_REPO_ACCESS_IS_OK=yes; "
    def snaps(s, src, frm):
        out = call(["borg", "list", "--format", "{archive}{TAB}{time:%Y-%m-%dT%H:%M:%S}{TAB}{hostname}{NL}", s.repo], s.pre, ok=(0, 1))
        pat = re.compile(re.escape(s.name) + r"-[0-9]{4}-[0-9]{2}-[0-9]{2}T")
        L = [x.split("\t") for x in out.decode(errors="surrogateescape").splitlines()]
        L = [x for x in L if len(x) > 2 and pat.match(x[0])]
        me = (man.get("hostname") or "").split(".")[0]
        own = [x for x in L if x[2].split(".")[0] == me]
        if L and not own and me: s.note = f"the archives called {s.name}-… there were made by {', '.join(sorted({x[2] for x in L})[:3])}, not by {me}"; own = L
        return newest_first([(x[0], moment(x[1])) for x in own])
    def files(s, sid, frm):
        out, s.links = [], set()
        for x in call(["borg", "list", "--json-lines", f"{s.repo}::{sid}"], s.pre, ok=(0, 1)).splitlines():
            d = json.loads(x); m = d.get("mode") or ""
            if d.get("type") == "l": s.links.add("/" + d["path"].lstrip("/"))
            out.append(("/" + d["path"].lstrip("/"), d.get("type") == "d", sum(1 << (8 - i) for i, c in enumerate(m[1:10]) if c in "rwxst")))
        return out
    def bring(s, sid, frm, to, miss, over):
        base, strip = ("/", []) if frm == to else (to, ["--strip-components", str(len([x for x in frm.split("/") if x]))])
        for b in batches(lambda m: ["pp:" + (frm.strip("/") + ("/" + m if m else "")).lstrip("/")], miss or [""]):
            call(["borg", "extract", *strip, f"{s.repo}::{sid}", *b], s.pre, ok=(0, 1), cwd=base)
class Kopia:
    note, root, stamps = "", False, True
    def __init__(s, j, n):
        r = ([{"repo": j["repo"]}] + list(j.get("extra_repos") or []))[n - 1]
        pf = saved(real(r.get("password_file") or j.get("password_file") or f"~/.config/backupmanager/restic-secrets/{j['name']}.pass"))
        base, old = CFG + "/kopia", CFG + f"/kopia/{j['name']}.config"
        if n == 1:
            cfg = f"{base}/{j['name']}--main-{hashlib.sha256(r['repo'].encode()).hexdigest()[:12]}.config"
            if not os.path.exists(saved(cfg)) and os.path.exists(saved(old)): cfg = old
        else:
            cfg = f"{base}/{j['name']}--{re.sub(r'[^A-Za-z0-9_-]+', '-', r['repo']).strip('-_').lower()[:48].strip('-_') or 'repo'}.config"
        s.k = ["kopia", "--config-file", saved(cfg)]
        s.pre = f'export KOPIA_PASSWORD="$(cat {shlex.quote(pf)})" KOPIA_CHECK_FOR_UPDATES=false; '
    def snaps(s, src, frm):     # (one per folder; asked for a folder it has none of, kopia names those of the folder above)
        for p in dict.fromkeys((src, frm)):
            L = [x for x in json.loads(call([*s.k, "snapshot", "list", p, "--json"], s.pre) or b"[]") or [] if (x.get("source") or {}).get("path") == (p.rstrip("/") or "/")]
            if L: return newest_first([(x["id"], moment(x.get("startTime"))) for x in L])
        return []
    def files(s, sid, frm):
        out = []
        # (the listing ends with a line break: not part of the last name — it made every snapshot's last file "missing")
        for x in call([*s.k, "ls", "-r", sid], s.pre).decode(errors="surrogateescape").removesuffix("\n").split("\n"):    # ("ID/folder/file")
            if x.startswith(sid + "/") or not out: out.append(x)
            else: out[-1] += "\n" + x       # (a name with a line break in it: the rest of it, not a line of its own)
        return [(frm.rstrip("/") + x[len(sid):].rstrip("/"), x.endswith("/"), 0) for x in out if x.startswith(sid + "/")]
    def bring(s, sid, frm, to, miss, over):
        if over: call([*s.k, "snapshot", "restore", sid, to], s.pre); return
        # (--skip-existing only skips a file that's the same: one you changed was replaced. With these it goes round all that's there, counts each
        # one as an error and ends "fine" whatever happened - so its own words decide)
        out = call(["bash", "-c", 'exec "$@" 2>&1', "kopia", *s.k, "snapshot", "restore", "--no-overwrite-files", "--no-overwrite-symlinks", "--ignore-errors", sid, to], s.pre)
        bad = [x for x in re.split(r"[\r\n]+", out.decode(errors="replace")) if re.search("error|fail|denied", x, re.I) and not re.match("Restored |Restoring |Processed ", x)
               and not re.search("already exist|not overwrite existing", x, re.I)]
        if bad: raise No(bad[-1].strip()[:300])
class Tar:
    note, root, stamps = "", False, False      # (stamps: a file only gets its date when it's whole. tar and restic also date one that an error cut short)
    def __init__(s, j, n):
        r = ([{"repo": j["repo"]}] + list(j.get("extra_repos") or []))[n - 1]
        s.dir, s.name, s.src = real(r["repo"]).rstrip("/"), r.get("tag") or j.get("tag") or j["name"], [was(x) for x in sources(j)]
        if s.dir.startswith("rclone:"): s.dir = s.dir[7:]
        s.pf = saved(real(r.get("password_file") or j.get("password_file") or f"~/.config/backupmanager/restic-secrets/{j['name']}.pass"))
        s.base = os.path.dirname(s.src[0].rstrip("/")) if len(s.src) == 1 else "/"
        s.far, s.extra = not local(s.dir), "--acls --xattrs " if j.get("keep_extra") else ""
    def snaps(s, src, frm):
        names = call(["rclone", "lsf", "--files-only", s.dir]).decode(errors="surrogateescape").splitlines() if s.far else os.listdir(s.dir) if os.path.isdir(s.dir) else None
        if names is None: raise No(f"{s.dir} isn't there")
        pat = re.compile(re.escape(s.name) + r"-(\d{4}-\d\d-\d\d_\d\d-\d\d-\d\d)\.(tar(\.\w+)?|t\w+)(\.gpg)?")
        return newest_first([(n, moment(pat.fullmatch(n).group(1))) for n in names if pat.fullmatch(n)])
    def read(s, n, tail, **k):
        q = shlex.quote
        c = n[:-4] if n.endswith(".gpg") else n
        un = "zstd -dc" if c.endswith(".zst") else "gzip -dc" if c.endswith((".gz", ".tgz")) else "xz -dc" if c.endswith(".xz") else "bzip2 -dc" if c.endswith(".bz2") else "cat"
        cat = ("rclone cat " if s.far else "cat -- ") + q((s.dir if s.dir.endswith(":") else s.dir + "/") + n)
        gpg = f" | gpg --batch --yes --pinentry-mode loopback --passphrase-file {q(s.pf)} -d 2>/dev/null" if n.endswith(".gpg") else ""
        return call(["bash", "-c", f"set -o pipefail; {cat}{gpg} | {un} | {tail}"], **k)
    def files(s, sid, frm):
        out, s.links = [], set()      # (tar writes a line break in a name as \n, and any byte that isn't a letter as \ooo)
        for x in s.read(sid, "LC_ALL=C tar --quoting-style=escape -t").split(b"\n"):
            x = re.sub(rb"\\([0-7]{3}|.)", lambda m: bytes([int(m.group(1), 8)]) if len(m.group(1)) == 3 else {b"n": b"\n", b"t": b"\t", b"r": b"\r", b"a": b"\a", b"b": b"\b", b"f": b"\f", b"v": b"\v"}.get(m.group(1), m.group(1)), x)
            if x: out.append((os.path.join(s.base, os.fsdecode(x)).rstrip("/"), x.endswith(b"/"), 0))
        for f in {p for p, d, _ in out if not d} & {x.rstrip("/") for x in s.src}:      # (one file - or the folder was a link by then? Only the long list says)
            if s.read(sid, f"LC_ALL=C tar --no-wildcards -tv -- {shlex.quote(os.path.relpath(f, s.base))}").startswith(b"l"): s.links.add(f)
        return out
    def bring(s, sid, frm, to, miss, over):      # (members as they're called in the archive; another user name's folder goes to this one)
        rel = os.path.relpath(frm, s.base)
        fd, lst = tempfile.mkstemp(dir=W)
        with os.fdopen(fd, "wb") as fh: fh.write(b"".join(os.fsencode(m if m and rel == "." else os.path.join(rel, m) if m else rel) + b"\0" for m in miss or [""]))
        deep = len([x for x in rel.split("/") if x not in ("", ".")])
        s.read(sid, f"tar -x -p {s.extra}{'' if over else '--skip-old-files '}--no-wildcards --strip-components={deep} -C {shlex.quote(to)} --null -T {shlex.quote(lst)}")
ENGINE = {"restic": Restic, "borg": Borg, "kopia": Kopia, "tar": Tar, "backrest": Backrest}
def sources(j):
    return [real(x) for x in (j.get("sources") or [j.get("source", "")]) if x]
def left_out(snap, p, d):      # does the plan leave out this folder, mounted inside its folder p? (or all that's in it)
    names = snap.strip("/").split("/")
    def fits(pat, N): return not N if not pat else any(fits(pat[1:], N[i:]) for i in range(len(N) + 1)) if pat[0] == "**" else bool(N) and fnmatch.fnmatchcase(N[0], pat[0]) and fits(pat[1:], N[1:])
    for e in d.get("excludes") or []:
        pat = [x for x in e.split("/") if x]
        while pat[-1:] in (["*"], ["**"]): pat.pop()
        if pat and any(fits(pat if e.startswith("/") else ["**"] + pat, names[:n]) for n in range(len([x for x in p.split("/") if x]) + 1, len(names) + 1)): return True
    return False
def plan_folders(d):      # what one destination of a Backrest plan reads: (the folder here, what Backrest's container calls it), as the app works it out
    tidy = lambda p: p.rstrip("/") or "/"
    P = [tidy(p if p.startswith("/") else "/" + re.sub(r"^(?:\./)+", "", p)) for p in d.get("paths") or []]
    M = sorted([(tidy(m["snap"]), tidy(m["host"])) for m in d.get("maps") or []], key=lambda m: len(m[0]))
    if not M: return [(p, p) for p in P]
    if not d.get("real_paths"):      # (a mapping that has nothing to do with its folders isn't in any backup)
        return [(h, m) for m, h in M if not P or any(under(p, m) or (under(m, p) and not left_out(m, p, d)) for p in P)]
    out = []
    for p in P:
        top = [(m, h) for m, h in M if under(p, m)][-1:]
        L = [(tidy(h.rstrip("/") + p[len(m.rstrip("/")):]), p) for m, h in top] + [(h, m) for m, h in M if m != p and under(m, p) and not left_out(m, p, d)]
        out += L or [(p, p)]
    return list(dict.fromkeys(out))
def places(kind, j, ns=None):      # every folder of the job, as each of its places calls it → {here: the folder as the settings call it, to: where its files are,
    # names: {place: what it's called in the backups there, newest way first}, inner: {name: what's in it but is another folder of the job}, mount, links,
    # points: [(a folder in it that the plan mounts another one on, that one)]}
    if kind != "backrest": return [{"here": s, "to": s, "names": dict.fromkeys(range(1, len(dests(kind, j)) + 1), [was(s)]), "inner": {}, "mount": "", "links": [], "points": []} for s in sources(j)]
    D, out = [j] + list(j.get("merged_plans") or []), {}
    for n in ns or [n for n in range(1, len(D) + 1) if not off(kind, j, n)] or range(1, len(D) + 1):
        d, mine = D[n - 1], []
        for here, name in plan_folders(d):
            # (a folder behind a link is backed up as the place the link led to. The app wrote down where that was: the link isn't in the backup,
            # and not on a new computer. Without that note: where it leads here, if it does)
            k = (d.get("links_seen") or {}).get(here) or {}
            to = k.get("real") or os.path.realpath(here)
            N = [name] if d.get("maps") and not d.get("real_paths") else [k.get("name") or to, to, here, *(k.get("was") or []), name]
            N = list(dict.fromkeys(y for x in N for y in (was(x), x)))
            e = out.setdefault(to, {"here": here, "to": to, "names": {}, "inner": {}, "mount": k.get("mount", ""), "links": [], "points": []})
            e["mount"] = e["mount"] or k.get("mount", "")
            e["links"] += [x for x in k.get("links") or [] if x not in e["links"]]
            e["names"].setdefault(n, []); e["names"][n] += [x for x in N if x not in e["names"][n]]
            mine.append((to, was(name)))
        # (a disk mounted inside another folder of the plan: its files go to its own place, never into the folder around it)
        for to, name in mine:
            for x in out[to]["names"][n]: out[to]["inner"].setdefault(x, []).extend(y for t, y in mine if y != x and under(y, x) and t != to and not under(t, to))
            if d.get("maps") and not d.get("real_paths"): out[to]["points"] += [(to.rstrip("/") + y[len(was(name).rstrip("/")):], t) for t, y in mine if y != was(name) and under(y, was(name))]
    return list(out.values())

def jobs():
    # (backups first: they hold permissions and links, a sync's copy often doesn't. Then the syncs, whose copy may be newer)
    for j in st.get("restic_jobs", []):
        yield f"restic:{j['name']}", "restic", j
    for j in st.get("backup_jobs", []):
        yield f"{j.get('engine', 'borg')}:{j['name']}", j.get("engine", "borg"), j
    for j in st.get("backrest_jobs", []):
        yield f"backrest:{j['name']}", "backrest", j
    for j in st.get("syncs", []):
        yield f"sync:{j['id']}", "sync", j
def sync_dests(j):      # (as the app reads them: the list while it still matches the text; else the text, where a comma may be part of a name)
    L, whole = j.get("dests"), str(j.get("dest", "")).strip()
    if isinstance(L, list) and L and all(isinstance(d, str) and d.strip() for d in L) and (not whole or ",".join(L) == str(j.get("dest", ""))): return [d.strip() for d in L]
    parts = [d.strip() for d in whole.split(",") if d.strip()]
    if len(parts) > 1 and not all(p.startswith(("/", "~")) or re.match(r"^[^/]+:", p) for p in parts): return [whole]
    return parts
def dests(kind, j):
    if kind == "sync": return sync_dests(j)
    if kind == "backrest": return [no_login(d["uri"]) for d in [j] + list(j.get("merged_plans") or [])]
    return [no_login(r["repo"]) for r in [j] + list(j.get("extra_repos") or [])]
def off(kind, j, n):      # (switched off in the app: its copy may be old)
    return kind != "sync" and bool(([j] + list(j.get("merged_plans") or j.get("extra_repos") or []))[n - 1].get("disabled"))
def units(kind, j):
    if kind == "sync": return [f"rclone-sync-{j['id']}", f"backupmanager-sync-{j['id']}"]
    return [f"backupmanager-backrest-{j['name']}"] if kind == "backrest" else [f"{kind}-backup-{j['name']}"]
def pin(p):
    for loc in dict.fromkeys((p, was(p))):
        k = loc[:-1] if loc.endswith("/") and not loc.endswith(":/") else loc
        try:
            t = open(saved(CFG + "/sync-markers/" + hashlib.sha256(k.encode()).hexdigest()[:16])).read()
            return dict(x.split("=", 1) for x in t.splitlines() if "=" in x)
        except (OSError, ValueError): pass
    return {}
def mounted(mp):      # (a folder mounted at another place of the same disk - a bind mount - is on the list, and looks like no mount point)
    try: L = [re.sub(rb"\\([0-7]{3})", lambda m: bytes([int(m.group(1), 8)]), x.split()[4]) for x in open("/proc/self/mountinfo", "rb")]
    except OSError: L = []
    return os.path.ismount(mp) or os.fsencode(os.path.realpath(mp)) in L
def away(p, mp=""):   # the drive or share this folder was on isn't connected: files brought "back" would fill the system disk instead. (mp: known already)
    mp = mp or pin(p).get("mount", "")
    if mp and mp not in ("/", "/home", "/var", "/srv", "/opt", "/usr") and not under(HOME, mp): return "" if mounted(mp) else mp
    if not mp and p.startswith(("/media/", "/run/media/", "/mnt/")):
        a = p
        while not os.path.isdir(a): a = os.path.dirname(a)
        if os.stat(a).st_dev == os.stat("/").st_dev and not any(mounted(a[:n]) for n, c in enumerate(a + "/") if n and c == "/"): return p
    return ""
def skipped(n): return any(fnmatch.fnmatchcase(n, x) for x in SKIP)
def has_files(p):      # (anything but markers and temporary files)
    for dp, ds, fs in os.walk(p):
        ds[:] = [d for d in ds if not skipped(d)]
        if any(not skipped(f) for f in fs) or any(os.path.islink(os.path.join(dp, d)) for d in ds): return True
    return False
def there(p, root=False):
    return subprocess.call([*SUDO, "test", "-d", p]) == 0 if root else os.path.isdir(p)

def in_copy(R, names, to, inner):     # its newest snapshots there that hold files of this folder, under any of its names → (id, when, files, its folder's mode, are
    # there newer ones, is it one file (its place is then the folder it's in), the name) or None
    L = newest_first({sid: (sid, when) for f in names for sid, when in R.snaps(to, f)}.values()); R.link = ""
    # (the newest backup may have been made after the files were gone, or while that folder was skipped: the newest one that has any. One with only
    # the link in it is quick to look at: it never counts)
    n = 0
    for sid, when in L:
        n += 1
        if n > 40 and not R.link: break
        for f in names:
            base = f.rstrip("/")
            if R.__dict__.get("last", ("",))[0] != sid: R.last = (sid, R.files(sid, f))
            # (a link to a folder is only the link in a backup: what's behind it isn't there)
            if any(p == base and not d for p, d, _ in R.last[1]) and not (os.path.islink(to) and os.path.isdir(to)):
                if base in getattr(R, "links", ()) and not os.path.isfile(to): R.link = f; continue
                up = os.path.dirname(base)
                return sid, when, [(os.path.basename(base), False)], next((m for p, d, m in R.last[1] if p == up and d), 0), when != L[0][1], True, f
            inside = [(p[len(base) + 1:], d) for p, d, _ in R.last[1] if p.startswith(base + "/") and not any(under(p, x) for x in inner.get(f, []))]
            inside = [(p, d) for p, d in inside if p and p.split("/")[-1] not in LEFT and not under(os.path.join(to, p), NOTES)]     # (notes of a restore that was going on)
            if any(not d for _, d in inside): return sid, when, inside, next((m for p, d, m in R.last[1] if p == base and d), 0), when != L[0][1], False, f
    return None
def unknown(P, R):     # folders in the newest backups that aren't in the settings under any name
    known = [x for e in P for L in e["names"].values() for x in L]
    return sorted({x for r in R if r for x in getattr(r, "tops", ()) if not any(under(x, y) or under(y, x) for y in known)})
def they_hold(E, L):
    one = len(L) == 1
    x = f"they hold {', '.join(L[:5])}{', …' if len(L) > 5 else ''}, which isn't in the settings by that name: if {E['here']} was a link to {'that' if one else 'one of those'}"
    if E["links"]: return x + " when they were made, its files are there: bring them back by hand"
    return x + f", its files are there. Make the link again (sudo ln -s {shlex.quote(L[0]) if one else 'FOLDER'} {shlex.quote(E['here'])}) and run this script again"
def not_there(E, P, R):     # why no backup holds files of this folder: never "there's nothing" when they may be there under another name
    why = "only the link itself is in the backups there, not the files it led to" if any(getattr(r, "link", "") for r in R if r) else "no backup there holds files of it"
    if E["links"]: why += f" (looked for as {' and '.join(dict.fromkeys(x for L in E['names'].values() for x in L))})"
    L = unknown(P, R)
    return why + (". But " + they_hold(E, L) if L else "")
def check_backup(kind, j, only):
    # every place that is on is asked; those whose copy is as new as the newest (within a day: one run fills them one after the other)
    # are each compared: a USB drive last plugged in a month ago is never taken for the newest
    res, R, bad = [], {}, []
    for n in only or [n for n in range(1, len(dests(kind, j)) + 1) if not off(kind, j, n)] or range(1, len(dests(kind, j)) + 1): R[n] = None
    for n in R:
        try: R[n] = ENGINE[kind](j, n)
        except (No, OSError, KeyError, IndexError, ValueError) as e: bad.append((n, str(e) or type(e).__name__))
    P = places(kind, j, sorted({*R, *(n for n in range(1, len(dests(kind, j)) + 1) if not off(kind, j, n))}))
    for E in P:
        to = E["to"]; a = away(to, E["mount"] or pin(E["here"]).get("mount", ""))
        if a: res.append({"to": to, "here": E["here"], "state": "away", "why": a}); continue
        got = {}
        for n, r in R.items():
            if not r or n not in E["names"] or any(n == b for b, _ in bad): continue
            try: got[n] = in_copy(r, E["names"][n], to, E["inner"])
            except (No, OSError, KeyError, ValueError) as e: bad.append((n, str(e) or type(e).__name__))
        got = {n: g for n, g in got.items() if g}
        if not got:
            res.append({"to": to, "state": "error" if bad else "nocopy", "why": bad[0][1] if bad else not_there(E, P, R.values())}); continue
        now = time.time() + 86400; top_t = max((g[1] for g in got.values() if g[1] < now), default=max(g[1] for g in got.values()))
        for n in got:
            sid, when, inside, mode, older, one, frm = got[n]
            if one and os.path.basename(to) != os.path.basename(frm):      # (a folder Backrest saw under another name)
                if not lost(os.path.dirname(to), [os.path.basename(to)], R[n].root): res.append({"to": to, "state": "ok"})
                else: res.append({"to": to, "state": "error", "why": f"{to} is gone; it's called {frm} in the backup: bring it back by hand"})
                continue
            if when < top_t - 86400 and not only: continue
            odd = [p for p, d in inside if not d and "�" in p]       # (a name the tool can't give as it is)
            inside = [(p, d) for p, d in inside if "�" not in p]
            at, old = (os.path.dirname(to), os.path.dirname(frm)) if one else (to, frm)
            gone = lost(at, [p for p, _ in inside], R[n].root, wild=isinstance(R[n], Borg))
            files = [p for p, d in inside if not d]; miss = [p for p in files if p in gone]
            cut, mine = half(at, files), sorted(half(at, files, "n"))
            # (a folder that's gone as a whole is asked for once, not file by file)
            # (unless something in it isn't this folder's: then what's in it, one by one)
            rest = [y[len(frm.rstrip("/")) + 1:] for y in E["inner"].get(frm, [])]; split = {x for x, d in inside if d and any(under(y, x) for y in rest)}
            top = [p for p, _ in inside if p in gone and p not in split and (os.path.dirname(p) not in gone or os.path.dirname(p) in split)]
            res.append({"to": to, "dir": at, "frm": old, "one": inside[0][0] if one else "", "at": n, "state": "ok" if not miss else "empty" if len(miss) == len(files) and not cut else "part", "cut": len(cut), "mine": len(mine), "mine_eg": mine[:3], "sid": sid, "when": shown(when),
                        "older": older, "n": len(miss), "miss": top, "all": files if rest else [], "eg": miss[:3], "mode": mode, "odd": len(odd), "note": R[n].note, "off": off(kind, j, n)})
            if E["here"] != to: res[-1]["here"] = E["here"]
            # (an older copy under the old name, and the newest ones hold a folder nobody knows here: the newer files are probably in that one)
            L = unknown(P, [R[n]]) if kind == "backrest" and R[n].newest > when else []
            if L: res[-1].update(state="unsure", hint="the newest backups hold nothing under that name. But " + they_hold(E, L))
            if miss and (R[n].note or off(kind, j, n)): res[-1]["state"] = "unsure"
            if not miss and off(kind, j, n): res[-1]["state"] = "unsure"
    for a, t in dict.fromkeys(tuple(x) for E in P for x in links_other(E) if not away(E["to"], E["mount"] or pin(E["here"]).get("mount", ""))):
        res.append({"to": a, "state": "elsewhere", "why": f"{a} was a link to {t} on the old computer. Something else is there now, and is left as it is: the job would read that. "
                    f"Move it away (sudo mv {shlex.quote(a)} {shlex.quote(a + '.other')}) and run this script again: it makes the link"})
    for n, why in bad:
        if not any(r["state"] == "error" for r in res): res.append({"to": dests(kind, j)[n - 1], "state": "unseen", "why": why})
    return res
def lost(base, names, root, wild=False):     # which of these aren't there (as root when only root may look), or only half: begun by a restore that never finished
    # (wild: Borg gives each byte of a name that isn't UTF-8 as "?" - a résumé.doc from a Latin-1 computer is "r?sum?.doc": there when a name of that shape is)
    code = ("import os,sys,glob; b=os.fsencode(sys.argv[1]); w=sys.argv[2]=='1'; "
            "there=lambda x: os.path.lexists(os.path.join(b,x)) or (w and b'?' in x and bool(glob.glob(os.path.join(glob.escape(b),glob.escape(x).replace(b'[?]',b'?'))))); "
            "sys.stdout.buffer.write(b'\\0'.join(x for x in sys.stdin.buffer.read().split(b'\\0') if x and not there(x)))")
    return {os.fsdecode(x) for x in py(code, base, "1" if wild else "0", root=root, data=b"\0".join(os.fsencode(x) for x in names)).split(b"\0") if x} | half(base, names)
def half(base, names, kinds="ot"):
    H, b = {p for p, k in halves().items() if k in kinds}, os.path.realpath(base)
    return {x for x in names if os.path.join(b, x) in H} if H else set()

COMMANDS = re.compile(r"^(ssh|(?!(md5sum|sha1sum|server)_command$).*_command)$", re.I)
def for_root(files=False):    # why root may not use your rclone config: something in it runs a program, or names a file of yours. (Asked of rclone itself, run
    # as you: it reads the file as it will be read — quotes, colons, an encrypted one)
    c, pw = CONF, saved(CFG + "/secrets/rclone-config.pass")
    if not os.path.isfile(c): return ""
    try: d = json.loads(call(["rclone", "config", "dump", "--ask-password=false"], f"export RCLONE_CONFIG={shlex.quote(c)}; [ -r {shlex.quote(pw)} ] && export RCLONE_CONFIG_PASS=\"$(cat {shlex.quote(pw)})\"; ") or b"{}")
    except (No, ValueError) as e: return f"it can't be checked ({e})"
    for name, r in d.items():
        for k, v in (r if isinstance(r, dict) else {}).items():
            if v and COMMANDS.match(k): return f"[{name}] has a setting that runs a program ({k})"
            if v and k.lower() in ("shared_credentials_file", "config_file"): return f"[{name}] names a file that may run a program ({k})"
            if files and v and k.lower().endswith("_file"): return f"[{name}] names a file of yours ({k})"
    return "it's encrypted" if files and open(c, errors="replace").read(200).lstrip().startswith(("# Encrypted rclone", "RCLONE_ENCRYPT_V0")) else ""
CONF = saved(os.environ.get("RCLONE_CONFIG") or HOME + "/.config/rclone/rclone.conf")
def sync_env(j):
    c, pw = CONF, saved(CFG + "/secrets/rclone-config.pass")
    if j.get("trigger") == "cron-root" and os.path.exists(c):     # (root works on a copy, checked: your file stays yours)
        t = W + "/rclone-root.conf"
        if not os.path.exists(t):
            why = for_root()
            if why: raise No("root can't use your rclone config: " + why)
            with os.fdopen(os.open(t, os.O_WRONLY | os.O_CREAT, 0o600), "wb") as fh: fh.write(open(c, "rb").read())
        c = t
    q = shlex.quote
    return f"export RCLONE_CONFIG={q(c)} RCLONE_ASK_PASSWORD=false RCLONE_DRIVE_SKIP_SHORTCUTS=true; [ -r {q(pw)} ] && export RCLONE_CONFIG_PASS=\"$(cat {q(pw)})\"; "
def skip_of(j):      # the job's own "Skip these" list: what it names was left out on purpose, not lost
    out = []
    for line in j.get("skip") or []:
        p = re.split(r"(?:^|\s)#(?:\s|$)", str(line), maxsplit=1)[0].strip()
        if not p: continue
        if any(c in p for c in "*?"):
            b = re.match(r"^(.*)\{([^{}]*)\}(.*)$", p)
            out += [b.group(1) + x + b.group(3) for x in b.group(2).split(",")] if b and j.get("tool") == "rsync" else [p]
        else:
            p = p.rstrip("/") or "/"
            p = re.sub(r"([\[\]\\])", r"\\\1", p) if j.get("tool") == "rsync" and "[" in p else p if j.get("tool") == "rsync" else re.sub(r"([\[\]{}*?\\])", r"\\\1", p)
            out += [p, p + "/**"]
    return out
SSH = "ssh -o BatchMode=yes -o ConnectTimeout=15 -o ServerAliveInterval=30 -o ServerAliveCountMax=6"
SAID = []
KEPT = ".backupmanager-kept/replaced-" + os.environ.get("KIT_STAMP", "x")
def reverse(j, src, dst, dry, newer, names=None):    # the sync the other way round: adds what's missing in src — and (kept aside) replaces what's newer in
    # dst: "time", or what differs: "size" → what's missing, what's newer, folders that are missing (rclone: one list, makes folders itself).
    # names (rsync): only these, as the look before gave them: a whole run also gives the folders that are there the copy's owner and permissions
    root = j.get("trigger") == "cron-root"
    if j.get("tool") == "rsync":
        if names is not None and not names: return [], [], []
        a = ["rsync", "-a", "--timeout=600", "--partial-dir=.rsync-partial", "--out-format=%i %n", "-e", SSH, *[f"--exclude={x}" for x in SKIP + skip_of(j)]]
        a += ["--update", "--modify-window=1"] + ([] if dry else ["--backup", "--backup-dir=" + KEPT, "--no-perms", "--no-owner", "--no-group"]) if newer else ["--ignore-existing"]
        a += ["--files-from=-", "--from0", "--no-implied-dirs"] if names is not None else []
        # ("./": a name that starts with # is no comment)
        go = lambda x: call(a + x + [dst.rstrip("/") + "/", src.rstrip("/") + "/"], root=root, data=b"\0".join(b"./" + os.fsencode(x) for x in names or [])).split(b"\n")
        # (what the job keeps comes back too: without it, its next run took the ACLs, attributes and hard links from the copy as well)
        extra = ["-H", "-A", "-X"] if j.get("keep_extra") and not dry and not newer else []
        try: out = go((["-n"] if dry else []) + extra)
        except No as e:
            if not extra: raise
            out = go([]); SAID.append(f"{src}: the files are back, but not all of their ACLs, extended attributes or hard links could be: {e}")
        # (rsync writes a byte it can't show as \#ooo)
        hit = [(w, os.fsdecode(re.sub(rb"\\#([0-7]{3})", lambda m: bytes([int(m.group(1), 8)]), n))) for w, _, n in (x.partition(b" ") for x in out)]
        files = [(w, n) for w, n in hit if w[:2] in (b">f", b"<f", b"cL")]
        return [n for w, n in files if b"+++" in w], [n for w, n in files if b"+++" not in w], [n.rstrip("/") for w, n in hit if w[:2] == b"cd" and b"+++" in w and n != "./"]
    a = ["rclone", "copy", dst, src, "--ask-password=false", "--contimeout=30s", "--retries=3", "--use-json-log", "-v", "--stats=0",
         *[x for p in SKIP + [".backupmanager-kept/**", "lost+found/**", ".bm-restoring-*/**"] + skip_of(j) for x in ("--exclude", p)]]
    a += ["--update" if newer == "time" else "--size-only"] + ([] if dry else ["--backup-dir", src + ("" if src.endswith(":") else "/") + KEPT]) if newer else ["--ignore-existing"]
    r = subprocess.run((SUDO if root else []) + ["bash", "-c", sync_env(j) + 'exec "$@"', "kit", *a, *(["--dry-run"] if dry else [])], stdout=subprocess.PIPE, stderr=subprocess.PIPE)
    L = []
    for ln in r.stderr.decode(errors="replace").splitlines():
        try: L.append(json.loads(ln))
        except ValueError: L.append({"level": "error", "msg": ln})
    if r.returncode:
        bad = ([x.get("msg", "") for x in L if x.get("level") in ("error", "critical", "fatal")] or [""])[-1]
        if "backup-dir" in bad: bad = "this rclone can't keep what it replaces: a newer one is needed (https://rclone.org/downloads/)"
        if newer and not dry: put_back(j, src, L, root)
        raise No(bad[:300] or f"rclone: exit code {r.returncode}")
    return [x.get("object", "?") for x in L if x.get("skipped") == "copy" or str(x.get("msg", "")).startswith(("Copied (new)", "Skipped copy", "Not copying as --dry-run"))], [], []
def put_back(j, src, L, root):    # after a copy back that failed: rclone moves the old version aside BEFORE the new one has arrived, so a file
    # it couldn't finish was in neither place, and the mirror, turned on again, deleted it on the other side too. Those old versions go back; a file
    # whose new version did arrive stays as it is (the same as the sync's own bm_put_back)
    moved = {}
    for x in L:
        o, m = x.get("object"), str(x.get("msg", ""))
        if o and m.startswith(("Moved (server-side)", "Copied (server-side")): moved[o] = 1
        elif o and m.startswith("Moved into backup dir"): moved.pop(o, None)
    if not moved: return
    k = src + ("" if src.endswith(":") else "/") + KEPT
    fd, lst = tempfile.mkstemp(dir=W)
    with os.fdopen(fd, "w") as f: f.write("".join(n + "\n" for n in sorted(moved)))
    try:
        a = ["rclone", "move", k, src, "--ignore-existing", "--files-from-raw", lst, "--ask-password=false", "--contimeout=30s", "--retries=1", "-v"]
        for how in ("move", "copy"):      # (Ubuntu 24.04's rclone, 1.60, moves nothing out of a folder inside the one it goes to; it does copy)
            a[1] = how
            r = subprocess.run((SUDO if root else []) + ["bash", "-c", sync_env(j) + 'exec "$@"', "kit", *a], stdout=subprocess.PIPE, stderr=subprocess.PIPE)
            if b"overlapping remotes" not in r.stderr: break
        if r.returncode: SAID.append(f"{src}: files may be missing until the job runs once more; their earlier versions are in {k}")
    finally:
        os.unlink(lst)
def keeps_times(j, loc):    # (a place that doesn't keep file times can't say which copy is newer)
    if j.get("tool") == "rsync": return True
    try: return json.loads(call(["rclone", "backend", "features", loc if local(loc) else loc.split(":", 1)[0] + ":"], sync_env(j), j.get("trigger") == "cron-root")).get("Precision", 0) < 3600 * 10 ** 9
    except (No, ValueError, TypeError): return local(loc)
def knows(j, dst):    # a two-way sync that already ran on this computer: what's gone on one side, its next run deletes on the other
    h = hashlib.md5(f"{j['source']}|{dst}".encode()).hexdigest()
    if j.get("trigger") == "cron-root": return bool(call(["find", "/var/lib/backupmanager/root-sync/bisync", "-name", f"bisync_{h}*init"], root=True, ok=(0, 1)))
    return os.path.exists(f"{CFG}/bisync-initialized/bisync_{h}.init")
def check_sync(j, only):
    # against every place it goes to: a file only the second one still has, the first run would delete there
    src = real(j["source"])
    if local(src) and away(src): return [{"to": src, "state": "away", "why": away(src)}]
    res = []
    for n in only or range(1, len(sync_dests(j)) + 1):
        try: res.append(check_pair(j, src, n))
        except (No, OSError, KeyError, ValueError) as e: res.append({"to": sync_dests(j)[n - 1], "state": "unseen", "why": str(e) or type(e).__name__})
    if all(r["state"] == "unseen" for r in res): res = [dict(r, state="error") for r in res]
    # (a place that can't be looked at: a mirror could delete what only it has; a job that never deletes can't)
    elif j.get("mode", "oneway") == "oneway":
        for r in res:
            if r["state"] == "unseen": r["state"] = "blind"
    # (a file that a backup's restore left half is newer than the good one on the other side: this sync would put it over that)
    own = {os.path.join(os.path.realpath(src), x) for r in res for x in r.get("again", [])}      # (its own: it brings them again)
    H = [p for p, k in halves().items() if k != "n" and p not in own]
    for p in [src, *(real(d) for d in sync_dests(j))] if H else []:      # (a half file in the copy has the right size and date: it would stay, and come back from there)
        b = os.path.realpath(p)
        L = sorted(x[len(b.rstrip("/")) + 1:] for x in H if under(x, b)) if local(p) else []
        if L: res.append({"to": p, "state": "half", "n": len(L), "eg": L[:3]})
    return res
def begun(j, src):      # what this sync's own "bring them back" left half (an rclone before 1.63 writes right under the file's name)
    if not local(src): return []
    N = [n for n in notes() if n["key"] == f"sync:{j['id']}"]; b = os.path.realpath(src)
    return sorted(p[len(b.rstrip("/")) + 1:] for p, k in halves(N).items() if k != "n" and under(p, b)) if N else []
def check_pair(j, src, n):
    raw = sync_dests(j)[n - 1]; dst = real(raw); root = j.get("trigger") == "cron-root"
    if local(dst) and away(dst): raise No(f"{away(dst)} isn't connected (the drive or share it's on)")
    if local(dst) and not (there(dst, root)): raise No(f"{dst} isn't there")
    empty = False
    if local(src): empty = not has_files(src) if not root else not call(["find", "-H", src, "-mindepth", "1", "!", "-type", "d", "!", "-name", ".sync", "!", "-name", LEFT[1], "-print", "-quit"], root=True, ok=(0, 1))
    look = src
    if local(src) and j.get("tool") == "rsync" and not there(src, root): look = tempfile.mkdtemp(dir=W)    # (rsync needs a folder, also to only look)
    miss, _, _ = reverse(j, look, dst, True, "")
    again = begun(j, src)
    if again:
        have = set(reverse(j, tempfile.mkdtemp(dir=W), dst, True, "")[0]); again = [x for x in again if x in have]; miss += again
    newer, how = [], "time"
    if not empty and j.get("mode") != "bisync":
        how = "time" if keeps_times(j, src) and keeps_times(j, dst) else "size"
        a, b, _ = reverse(j, look, dst, True, how)
        newer = [x for x in b or a if x not in set(miss)]
    r = {"to": src, "frm": dst, "at": n, "n": len(miss), "eg": (miss + newer)[:3], "newer": len(newer), "how": how, "two": j.get("mode") == "bisync", "copy": j.get("mode") == "copy", "cut": len(again), "again": again}
    if empty: r["state"] = "empty" if miss else "nocopy"; r["why"] = f"{dst} has no files either"
    # (two-way: what's only on the other side comes over in its own first run, which never deletes)
    elif not (miss or newer): r["state"] = "ok"
    elif r["two"]: r["state"] = "part" if again or knows(j, raw) else "ok"
    else: r["state"] = "unsure" if newer and how == "size" else "part"
    return r

# (which of these, the folders above them and the top folder are there, and whose → a line of JSON. Nothing through a link out of the folder)
WALK = """import json,os,stat,sys
to=os.fsencode(sys.argv[1]); top=os.path.realpath(to)
def each(names):
    seen=set()
    for x in names:
        p=os.path.join(to,x) if x else to
        while p not in seen and len(p)>len(to):
            seen.add(p)
            d=os.path.realpath(os.path.dirname(p))
            if os.path.lexists(p) and (d==top or d.startswith(top.rstrip(b'/')+b'/')): yield p,os.lstat(p)
            p=os.path.dirname(p)
"""
STAT = WALK + """
s=os.stat(to)
print(json.dumps([[s.st_uid,s.st_gid],{os.fsdecode(p):[s.st_uid,s.st_gid,stat.S_IMODE(s.st_mode)] for p,s in each(sys.stdin.buffer.read().split(b'\\0'))}]))"""
# (what was there: as it was. What's new and came as root's, in a folder of yours: yours)
OWN = WALK + """
old,names=sys.stdin.buffer.read().split(b'\\n',1)
(u,g),old=json.loads(old)
if u and os.stat(to).st_uid==0: os.chown(to,u,g)
for p,s in each(names.split(b'\\0')):
    o=old.get(os.fsdecode(p))
    if o:
        if [s.st_uid,s.st_gid]!=o[:2] and os.geteuid()==0: os.lchown(p,o[0],o[1])
        if not os.path.islink(p) and stat.S_IMODE(os.lstat(p).st_mode)!=o[2]: os.chmod(p,o[2])
    elif u and s.st_uid==0: os.lchown(p,u,g)"""
def folder(to, root):     # the folder itself, when it's gone: closed to others first, then as the backup says; in a folder of yours it's yours
    code = """import os,sys
p=sys.argv[1]; need=[]
while not os.path.isdir(p): need.append(p); p=os.path.dirname(p)
s=os.stat(p)
for d in reversed(need):
    os.mkdir(d,0o700 if d==need[0] else 0o755)
    if os.geteuid()==0 and s.st_uid: os.chown(d,s.st_uid,s.st_gid)
print(1 if need else 0)"""
    return py(code, to, root=root).strip() == b"1"
def links_other(E):     # what's here under the name of one of the links on the way, and leads somewhere else: the job would read that, not what came back
    code = "import os,sys\nfor a,t in zip(sys.argv[1::2],sys.argv[2::2]): print(int(os.path.lexists(a) and os.path.realpath(a)!=os.path.realpath(t)))"
    return [x for x, n in zip(E["links"], py(code, *[y for x in E["links"] for y in x], root=True).split()) if n == b"1"] if E["links"] else []
def put_links(E):     # the links on the way to this folder that aren't here, made again. What's there under that name stays (the check says it)
    for at, to in E["links"]:
        x = call([sys.executable or "python3", "-I", "-c", """import os,sys
a,t=sys.argv[1:]
if os.path.lexists(a): sys.exit()
if not os.path.isdir(t): print(f'{a} was a link to {t}: not made again, as {t} is not there'); sys.exit()
if a.split('/')[1] in ('etc','usr','bin','sbin','lib','lib32','lib64','libx32','boot','dev','proc','sys'): print(f'{a} was a link to {t}: make it yourself, it is in a folder of the system'); sys.exit()
need,d=[],os.path.dirname(a)
while not os.path.isdir(d): need.append(d); d=os.path.dirname(d)
s=os.stat(d)
for x in need[::-1]: os.mkdir(x,0o755); os.chown(x,s.st_uid,s.st_gid)
os.symlink(t,a); os.lchown(a,s.st_uid,s.st_gid)
print(f'made the link again: {a} -> {t}')""", at, to], root=True).decode(errors="replace").strip()
        if x: print(x)
def put_points(E):     # (the empty folders the plan's script mounts its other folders on: without them every run fails)
    for p, t in dict.fromkeys(E["points"]):
        if there(E["to"], True) and there(t, True) and subprocess.call([*SUDO, "test", "-e", p]) != 0: folder(p, True)
def put_marker(p, crumbs, here=""):    # the folder is the right one, and whole: its own .sync marker back (never over another one)
    if not local(p):
        return
    f, rec = p.rstrip("/") + "/.sync", pin(p) or pin(here or p)
    if not os.path.lexists(f):
        body = "# backupmanager .sync safety marker: syncs and backups only run while this file is here.\n" + \
            "".join(f"{k}={rec[k]}\n" for k in ("id", "created", "generation", "host", "mount", "filesystem") if rec.get(k)) if rec.get("id") else ""
        try:
            with open(f, "x") as fh: fh.write(body)
        except PermissionError:
            call(["sh", "-c", '[ -e "$1" ] || [ -L "$1" ] || cat > "$1"', "sh", f], root=True, data=body.encode())
    if not os.path.lexists(p.rstrip("/") + "/" + LEFT[1]):     # (its breadcrumb is written again by the job's next run)
        for c in crumbs or []:
            if c.get("id") and c.get("role") != "destination" and c.get("path") in (p, was(p), here or p, was(here or p)):
                try: os.unlink(CFG + f"/hooks/crumbs/{os.path.basename(str(c['id']))}.seen")
                except OSError: pass

def put_state(d):
    f = CFG + "/state.json"
    with os.fdopen(os.open(f + ".kit", os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600), "w") as fh: json.dump(d, fh, indent=2); fh.flush(); os.fsync(fh.fileno())
    os.replace(f + ".kit", os.path.realpath(f))
J = {k: (kind, j) for k, kind, j in jobs()}
if KC == "jobs":       # key \t kind \t name \t what \t how many destinations \t its units \t new: not looked at
    if os.environ.get("KIT_DRY") != "1":
        try: dirs_back(); release()
        except (No, OSError) as e: print(e, file=sys.stderr)
    try: newer = json.load(open(W + "/newer.json"))      # (made since that backup: they go on as they are)
    except (OSError, ValueError): newer = []
    for k, (kind, j) in J.items():
        what = ", ".join(dict.fromkeys(E["here"] for E in places(kind, j))) if kind != "sync" else f"{j.get('source')} {'<->' if j.get('mode') == 'bisync' else '->'} {', '.join(dests(kind, j))}"
        print("\t".join([k, kind, str(j.get("label") or j.get("plan_id") or j.get("name") or j.get("id")), what, str(len(dests(kind, j))), " ".join(units(kind, j)), "new" if k in newer else ""]))
elif KC == "some":     # --from=local|cloud: its places of that kind (nothing: all of them)
    kind, j = J[KARG[0]]
    print(*[n for n, d in enumerate(dests(kind, j), 1) if local(real(d)) == (KARG[1] == "local") and not off(kind, j, n)])
elif KC == "place":
    kind, j = J[KARG[0]]
    for n in ([int(KARG[1])] if len(KARG) > 1 else range(1, len(dests(kind, j)) + 1)): print(f"{n}) {dests(kind, j)[n - 1]}" + (" (switched off: may be old)" if off(kind, j, n) else ""))
elif KC == "check":     # KEY [N…] → first line: ok | part | empty | unsure | elsewhere | blind | nocopy | half | away | error; then what to say
    kind, j = J[KARG[0]]; only = [int(n) for n in KARG[1:]]
    try: res = (check_sync if kind == "sync" else lambda j, o: check_backup(kind, j, o))(j, only)
    except (No, OSError, KeyError, IndexError, ValueError) as e: res = [{"to": "", "state": "error", "why": str(e) or type(e).__name__}]
    with open(f"{W}/chk.json", "w") as fh: json.dump(res, fh)
    S = [r["state"] for r in res]
    print(next((x for x in ("error", "away", "half", "unsure", "empty", "part", "elsewhere", "nocopy", "blind") if x in S), "ok"))
    said = set()
    for r in res:
        s, t = r["state"], r["to"]
        eg = "" if not r.get("eg") else " (" + ", ".join(r["eg"]) + (", …)" if r["n"] + r.get("newer", 0) > len(r["eg"]) else ")")
        of = f"the backup from {r.get('when')} in {dests(kind, j)[r['at'] - 1]}" if kind != "sync" and r.get("at") else r.get("frm", "")
        if s == "ok":
            x = f"whole: {t}" + (f" - {r['n']} file(s) are only on the other side: its first run brings them over" if r.get("two") and r.get("n") else "")
            if x not in said: print(x)
            said.add(x)
        elif s == "empty": print(f"EMPTY or gone: {t} - {r['n']} file(s) are in {of}")
        elif s in ("part", "unsure"):
            if r.get("hint"): print(f"can't tell for {t}: {r['hint']}")
            print(f"{t}: " + (" and ".join(x for x in (f"{r['n'] - r.get('cut', 0)} file(s) in {of} aren't here" if r["n"] > r.get("cut", 0) else "",
                f"{r.get('cut')} file(s) were only brought back in part, by a restore that didn't finish (they're in {of})" if r.get("cut") else "", f"{r.get('newer')} file(s) are " + ("newer" if r.get("how") == "time" else "different") + f" in {of}" if r.get("newer") else "") if x) or f"everything in {of} is here") + eg)
            if r.get("two"): print("  (this two-way sync would delete them on the other side too)")
            if r.get("off"): print("  (that place is switched off in the settings: its copy may be old)")
            if r.get("newer") and r.get("how") == "size": print("  (that place keeps no file times, so there's no telling which are newer: look yourself)")
            if r.get("copy"): print("  (this job never deletes: files you removed here yourself count too)")
        elif s == "half": print(f"{t}: {r['n']} file(s) were only brought back in part, by a restore that didn't finish{eg}. Bring them back with the backup job they came from first: this sync would put them over the good copies")
        elif s == "away": print(f"{r['why']} isn't connected (the drive or share it's on)")
        elif s == "nocopy": print(f"can't tell for {t}: {r['why']}")
        elif s == "elsewhere": print(r["why"])
        elif s == "unseen": print(f"not looked at: {t} - {r['why']}. If it holds newer files, run this again when it's there")
        elif s == "blind": print(f"not looked at: {t} - {r['why']}. This sync deletes there what isn't here, so it stays off until that was compared")
        else: print(f"couldn't look: {r['why']}")
        if r.get("here", t) != t and (s, t) not in said: print(f"  ({r['here']} in the settings: a link led from there to {t})")
        said.add((s, t))
        if r.get("note"): print(f"  ({r['note']})")
        if r.get("mine"): print(f"  ({r['mine']} file(s) here were changed after a restore that didn't finish, and are left as they are - have a look at them: {', '.join(r['mine_eg'])}{', …' if r['mine'] > 3 else ''})")
        if r.get("older"): print(f"  (newer backups hold nothing of {t}: this is the newest that does)")
        if r.get("odd"): print(f"  ({r['odd']} file(s) there have names that can't be compared: look yourself)")
elif KC in ("bring", "whole"):     # KEY: what the last check found missing comes back — or (whole) everything as it was in that backup
    kind, j = J[KARG[0]]
    try: res = json.load(open(f"{W}/chk.json"))
    except (OSError, ValueError) as e:
        print(e); sys.exit(1)
    done, bad = set(), []
    for r in res:
        if KC == "whole":
            if not r.get("sid") or r["to"] in done: continue
        elif r["state"] not in ("part", "empty", "unsure") or not (r.get("n") or r.get("newer")): continue
        done.add(r["to"])
        root = j.get("trigger") == "cron-root" if kind == "sync" else kind == "backrest"
        try:
            if kind == "sync":
                here = local(r["to"]); new = here and folder(r["to"], root)
                # (looked at first: only what's missing or newer is asked for, and what was there keeps its owner and permissions —
                # a copy on a USB stick or a share knows neither)
                cut = begun(j, r["to"]) if r.get("again") else []; cut = [x for x in r["again"] if x in cut] if cut else []      # (kept aside: then it's missing)
                if here and root and cut: careful(r["to"], cut, top=False)
                if cut: py("import os,shutil,sys\na,k=map(os.fsencode,sys.argv[1:])\nfor p in sys.stdin.buffer.read().split(b'\\0'):\n    q=os.path.join(a,k,p); os.makedirs(os.path.dirname(q),exist_ok=True); shutil.move(os.path.join(a,p),q)",
                           r["to"], KEPT, root=root, data=b"\0".join(os.fsencode(x) for x in cut))
                newer = reverse(j, r["to"], r["frm"], True, r["how"])[0 if j.get("tool") != "rsync" else 1] if r.get("newer") else []
                miss, _, dirs = reverse(j, r["to"], r["frm"], True, "")
                names = b"\0".join(os.fsencode(x) for x in [*miss, *dirs, *newer, *(f"{KEPT}/{x}" for x in newer + cut)])
                was_so = py(STAT, r["to"], root=root, data=names) if here else b""
                if here and root: careful(r["to"], [*miss, *dirs, *newer], top=False)
                if here: hold(r["to"])
                try:
                    with noted(KARG[0], r["to"], miss + newer, root, True) if here else contextlib.nullcontext():
                        if newer: reverse(j, r["to"], r["frm"], False, r["how"], newer)
                        reverse(j, r["to"], r["frm"], False, "", None if new else miss + dirs)
                finally:
                    if here: py(OWN, r["to"], root=root, data=was_so.strip() + b"\n" + names)
                continue
            # (the folder itself is made here, and some tools leave it as it's made: what the backup says about it counts)
            to, E = r["dir"], ENGINE[kind](j, r["at"])
            base, L = r["frm"].rstrip("/"), E.files(r["sid"], r["frm"]) if kind == "kopia" or (root and KC == "whole") else []
            L = [(p[len(base) + 1:], d) for p, d, _ in L if p.startswith(base + "/") and p not in getattr(E, "links", ())]
            if root: careful(to, [p for p, _ in L] if KC == "whole" else r["miss"], KC == "whole")
            hold(to)
            was_so = json.loads(py(KEEP, to, "1" if KC == "bring" else "0", root=root, data=b"\0".join(os.fsencode(x) for x in ([p for p, d in L if d] if kind == "kopia" else r["miss"]) or [""])))
            new = folder(to, root)
            miss = [r["one"]] if r["one"] else r.get("all") or None
            if KC == "bring":       # (another place may have brought some of them back already)
                gone = lost(to, r["miss"], root); miss = [x for x in r["miss"] if x in gone]
                if not miss: continue
            b, H = os.path.realpath(to), halves()
            H = {p: k for p, k in H.items() if k != "n" and (under(p, b) if miss is None else covered(p, b, set(miss)))}
            kept = [p for p, k in H.items() if k == "t"] if KC == "bring" else []      # (it may be yours: kept beside, like a settings file)
            if kept:
                x = ".before-restore-" + os.environ.get("KIT_STAMP", "x")
                py("import os,sys\nfor p in sys.stdin.buffer.read().split(b'\\0'): os.rename(p,p+os.fsencode(sys.argv[1]))", x, root=root, data=b"\0".join(os.fsencode(p) for p in kept))
                print(f"{len(kept)} file(s) were touched since they were brought back in part: kept beside as *{x}", file=sys.stderr)
            again = [p for p, k in H.items() if k == "o"] if KC == "bring" else []
            try:
                with noted(KARG[0], to, miss, root, E.stamps, was_so) as N:
                    # (Kopia goes round what's there, whole or not; restic can't write into a read-only file it left)
                    if again: py("import os,sys\nfor p in sys.stdin.buffer.read().split(b'\\0'): os.unlink(p) if sys.argv[1]=='1' else os.chmod(p,os.lstat(p).st_mode&0o777|0o200)",
                                 "1" if kind == "kopia" else "0", root=root, data=b"\0".join(os.fsencode(p) for p in again))
                    try: E.bring(r["sid"], r["frm"], to, miss, KC == "whole" or (bool(again) and kind != "kopia"))
                    finally: N.back()
            finally:
                if new and r.get("mode"): call(["chmod", "%o" % r["mode"], to], root=root)
        except (No, OSError, ValueError) as e:     # (one folder's trouble never keeps the others away)
            x = f"{r['to']}: {e}"
            if x not in bad: bad.append(x)
    try: release()
    except (No, OSError) as e: bad.append(f"a .sync marker that was put away for the time of the restore couldn't be put back: {e}")
    if bad:
        print("\n".join(bad)); sys.exit(1)
    for x in dict.fromkeys(SAID): print(x)
    try:
        for E in places(kind, j) if kind == "backrest" else []: put_links(E); put_points(E)
    except (No, OSError) as e:
        print(f"a link or a folder to mount on couldn't be made again: {e}")
elif KC == "fine":     # "it's fine as it is": what its restores left is as it should be
    for n in notes():
        if n["key"] == KARG[0]: drop_note(n["file"])
    release()
elif KC == "touching":     # KEY: the jobs that read or write where its files come back
    kind, j = J[KARG[0]]
    for p in ([real(j["source"])] if kind == "sync" else [E["to"] for E in places(kind, j)]):
        for k in dict.fromkeys(k for k, _ in touching(p) if local(p)): print(k)
elif KC == "half":     # KEY → is anything in its folders there only half?
    kind, j = J[KARG[0]]; H = [p for p, k in halves().items() if k != "n"]
    F = [e["to"] for e in places(kind, j)] if kind == "backrest" else sources(j) if kind != "sync" else [real(x) for x in [j["source"], *sync_dests(j)]]
    L = [x for x in H if any(local(p) and under(x, os.path.realpath(p)) for p in F)]
    if L: print(f"{len(L)} file(s) in its folders were only brought back in part ({', '.join(sorted(L)[:3])}{', …' if len(L) > 3 else ''})")
elif KC == "settle":     # what was written there is on the disk
    try:
        for x in KARG: on_disk(x, not under(x, HOME))
    except (No, OSError) as e:
        print(str(e).replace("the files are back", "they were written")); sys.exit(1)
elif KC == "resume":     # a sync an earlier run of this script paused: it isn't any more (one you had paused yourself stays so)
    f = CFG + "/state.json"; d = json.load(open(f)); was_ = json.load(open(W + "/state-then.json"))
    mine = {f"sync:{x.get('id')}" for x in was_.get("syncs") or [] if not x.get("paused")}
    for x in d.get("syncs", []):
        if f"sync:{x.get('id')}" in KARG and f"sync:{x.get('id')}" in mine and x.get("paused"): x["paused"] = False
    put_state(d)
elif KC == "edited":     # was this sync's schedule changed since the backup? (the crontab line in the backup is the old one)
    then = {f"sync:{x.get('id')}": x for x in json.load(open(W + "/state-then.json")).get("syncs") or []}.get(KARG[0])
    j = J[KARG[0]][1]
    print("yes" if then is None or differs(then, j, ("trigger", "schedule", "calendar", "cron", "interval", "scheduler", "every", "time")) else "no")
elif KC == "marker":
    kind, j = J[KARG[0]]
    try:
        if kind == "sync" and os.path.isdir(real(j["source"])): put_marker(real(j["source"]), j.get("crumbs"))
        for E in places(kind, j) if kind != "sync" else []:
            if os.path.isdir(E["to"]): put_marker(E["to"], j.get("crumbs"), E["here"])
            put_links(E); put_points(E)
    except (No, OSError) as e:
        print(e); sys.exit(1)
elif KC == "twoway":
    kind, j = J[KARG[0]]
    print("yes" if kind == "sync" and j.get("mode") == "bisync" else "no")
elif KC == "deletes":     # would its next run delete on the other side what's missing here?
    kind, j = J[KARG[0]]
    print("yes" if kind == "sync" and j.get("mode", "oneway") != "copy" else "no")
elif KC == "auto":     # does it run on its own?
    kind, j = J[KARG[0]]
    print("yes" if not j.get("paused") and (j.get("trigger") not in (None, "", "manual") if kind == "sync" else
          str(j.get("schedule") or "manual") not in ("manual", "") and j.get("timer_enabled", True) is not False) else "no")
elif KC == "rootconf":     # root's syncs to a cloud or server: root's own copy of your rclone config, where their script looks for it
    kind, j = J[KARG[0]]
    if j.get("trigger") == "cron-root" and j.get("tool") != "rsync" and any(not local(real(p)) for p in [j["source"], *dests(kind, j)]):
        try:
            m = re.search(r'^export RCLONE_CONFIG="(/var/lib/backupmanager/root-sync/rclone-\d+\.conf)"', call(["cat", f"/usr/local/lib/backupmanager/rclone-sync-{j['id']}.sh"], root=True).decode(errors="replace"), re.M)
            why = "its script isn't there" if not m else for_root(True) or ("" if os.path.isfile(CONF) else "there is none")
            if why: raise No(why)
            call(["install", "-D", "-m", "600", "-o", "root", "-g", "root", CONF, m.group(1)], root=True)
        except (No, OSError) as e:
            print(f"root needs its own copy of your rclone config, and that can't be made here: {e}"); sys.exit(1)
elif KC == "pause":     # the app shows these syncs as paused, with Resume on them
    f = CFG + "/state.json"
    d = json.load(open(f))
    for x in d.get("syncs", []):
        if f"sync:{x.get('id')}" in KARG and x.get("trigger") not in (None, "", "manual"): x["paused"] = True
    put_state(d)
PY
D() { KIT_DRY=$DRY KIT_STAMP=$(date +%Y-%m-%d_%H%M%S) python3 "$WORK/d.py" "$X" "$@" </dev/null; }
H info
NOTDONE=()      # (what was skipped or went wrong: said again at the end)
# a second run with the same backup ("run this again when its drive is connected"): your settings, and the jobs you made or changed since, stay as they are
AGAIN=""; STATE="$HOME/.config/backupmanager/state.json"; LAST="$HOME/.config/backupmanager/restoring/last"
SUM=$(sha256sum < "$X/manifest.json" | cut -d' ' -f1)
if [ "$FILESTOO" = 0 ] && [ -s "$STATE" ] && [ "$(sed -n 1p "$LAST" 2>/dev/null)" = "$SUM" ] && [ -n "$(sed -n '3,$p' "$LAST")" ]; then
    say "Your settings and scripts were put back from this same backup on $(sed -n 2p "$LAST"). Still paused: $(sed -n '3,$p' "$LAST" | sort -u | wc -l) job(s)."
    if ask "Leave the settings as they are now, and only look at these jobs again? (n: everything is put back again)" y; then
        H now && AGAIN=1 || warn "The settings here can't be read: everything is put back again."
    fi
fi
[ -n "$AGAIN" ] || ask "Rebuild this computer's backup setup from it?" y || exit 0

# ---------- 2. programs ----------
step "2. Programs the jobs use"
TOOLS=$(H tools)
say "Needed: ${TOOLS:-nothing special}"
if [ -n "$TOOLS" ] && ask "Install the missing ones (with $PM, needs sudo)$([ "$PM" = pacman ] && echo " — on Arch this also updates the whole system first")?" y; then
    for t in $TOOLS; do
        case "$t" in
            rclone) need rclone rclone ;;
            restic) need restic restic ;;
            borg) need borg borgbackup || need borg borg ;;
            kopia) command -v kopia >/dev/null 2>&1 || warn "Kopia isn't in most distributions — install it from https://kopia.io/docs/installation/" ;;
            rsync) need rsync rsync ;;
            zstd) need zstd zstd ;;
            inotifywait) need inotifywait inotify-tools ;;
            gpg) need gpg gnupg || need gpg gnupg2 || need gpg gpg2 ;;
            fuse) command -v fusermount3 >/dev/null 2>&1 || command -v fusermount >/dev/null 2>&1 || pkg_install fuse3 ;;
        esac
    done
    ok "Programs checked (anything that failed is listed above)."
fi
# (restic repositories made by restic 0.14 or newer (compressed, the default since) can't be opened by older ones —
# an older rescue system's package can be too old; the program from restic's own site works anywhere)
# (two-way syncs need rclone 1.66+; Debian's and Ubuntu's own packages are older: with those every run of them fails)
rclone_old() {
    local a b; read -r a b < <(rclone version 2>/dev/null | sed -n 's/^rclone v\([0-9]*\)\.\([0-9]*\).*/\1 \2/p')
    [ -n "$a" ] && [ "$a" -eq 1 ] && [ "$b" -lt 66 ]
}
rclone_now() {   # the current one from rclone's own site: its package, checked against the list of sums published with it
    local v f m ext d
    case "$(uname -m)" in x86_64) m=amd64 ;; aarch64) m=arm64 ;; armv7l) m=arm-v7 ;; *) return 1 ;; esac
    case "$PM" in apt-get) ext=deb ;; dnf|zypper) ext=rpm ;; *) return 1 ;; esac
    need curl curl || return 1
    # (a folder of its own: the installer reads the package as another user, and $WORK holds your passwords and keys)
    d=$(mktemp -d /tmp/bm-rclone-XXXXXX) || return 1
    PKGD="$d"
    v=$(curl -fsSL --proto '=https' --max-time 60 https://downloads.rclone.org/version.txt | sed -n 's/^rclone \(v[0-9.]*\)$/\1/p')
    [ -n "$v" ] || return 1
    f="rclone-$v-linux-$m.$ext"
    curl -fsSL --proto '=https' -o "$d/SHA256SUMS" "https://downloads.rclone.org/$v/SHA256SUMS" && curl -fsSL --proto '=https' -o "$d/$f" "https://downloads.rclone.org/$v/$f" || return 1
    ( cd "$d" && grep -F "  $f" SHA256SUMS | sha256sum -c --status - ) || { warn "The download doesn't match its published checksum: not used."; return 1; }
    chmod 755 "$d"; chmod 644 "$d/$f"      # (apt reads it as its own user)
    case "$PM" in apt-get) asroot apt-get install -y "$d/$f" ;; dnf) asroot dnf install -y "$d/$f" ;; zypper) asroot rpm -U "$d/$f" ;; esac
    rm -rf "$d"; PKGD=""; hash -r
}
if rclone_old && [ -n "$(H twoway 2>/dev/null)" ]; then
    warn "rclone here is $(rclone version | head -n 1 | cut -d' ' -f2): two-way syncs need 1.66 or newer, and your system's own package is older."
    if ask "Install the current one from rclone.org (checked against its published checksum)?" y; then
        if [ "$DRY" = 1 ]; then say "   would download it from https://downloads.rclone.org and install it"
        else rclone_now; rclone_old && warn "That didn't work. Get it from https://rclone.org/downloads/ - until then the two-way syncs stay paused."; fi
    fi
fi
RV=$(restic version 2>/dev/null | sed -n 's/^restic \([0-9]*\)\.\([0-9]*\).*/\1 \2/p')
read -r RV1 RV2 <<< "${RV:-9 9}"
if [ "$RV1" -eq 0 ] && [ "$RV2" -lt 14 ]; then
    warn "restic here is $(restic version | cut -d' ' -f2) — too old to open repositories made by restic 0.14 or newer. Get a current one: https://github.com/restic/restic/releases (one file: unpack it, make it executable, put it in /usr/local/bin)"
fi

# ---------- 3. files ----------
step "3. Settings, passwords, scripts and service files"
# (a list that can't be read is never taken for an empty one)
FILES=$(H files) || die "Couldn't read the list of files in the archive: nothing was put back."      # (shows any file refused)
[ -z "$AGAIN" ] || FILES=""
NROOT=$(awk -F'\t' '$4 == 1 && $5 != "reference"' <<<"$FILES" | wc -l)
[ -n "$AGAIN" ] || ask "Put back $(awk -F'\t' 'NF && $5 != "reference"' <<<"$FILES" | wc -l) file(s)$([ "$NROOT" -gt 0 ] && echo " ($NROOT of them as root)")?" y || { warn "Skipped: nothing was put back."; SKIP_FILES=1; }
[ -n "$AGAIN" ] || [ -n "${SKIP_FILES:-}" ] || [ "$DRY" = 1 ] || [ ! -e "$LAST" ] || { rm -f "$LAST"; sync -- "${LAST%/*}"; }      # (gone for good: after a power cut it would say that all of this was put back)
OLDHOME=$(H oldhome)
NF=0; KEPT=0; BADF=()
# put one file back ($1: "" or 1 = as root). Yours is copied aside FIRST; when that can't be done (a full disk), it's left alone. The new
# one is written beside it and swapped in whole, on the disk first: never half a file, or after a power cut an empty one, in the place of
# a good one
put_back() {   # put_back ROOT SRC DEST MODE
    local as=run S="" t="$3.restoring-$STAMP"; [ "$1" = 1 ] && { as=asroot; S="$SUDO"; }
    if $S test -f "$3" && ! same "$S" "$2" "$3"; then
        $as cp -p "$3" "$3.before-restore-$STAMP" || { $S rm -f "$3.before-restore-$STAMP" 2>/dev/null; return 1; }
        KEPT=$((KEPT+1))
        # (on the disk before the new one takes its place: a power cut could lose both)
        [ "$DRY" = 1 ] || $S sync -- "$3.before-restore-$STAMP" || return 1
    fi
    [ "$DRY" = 1 ] && { say "   would put back: $3"; return 0; }
    # (a link stays a link: the file it points to is replaced)
    if $S test -L "$3" && $S test -e "$3"; then set -- "$1" "$2" "$($S readlink -f -- "$3")" "$4"; t="$3.restoring-$STAMP"; fi
    $as install -D -m "$4" "$2" "$t" && same "$S" "$2" "$t" && { $S sync "$t" 2>/dev/null || sync; } && $as mv -f "$t" "$3" && return 0
    $S rm -f "$t" 2>/dev/null
    return 1
}
# same content? ($1: "" or the sudo command; cmp comes with diffutils, which some minimal systems leave out)
same() {
    if command -v cmp >/dev/null 2>&1; then $1 cmp -s -- "$2" "$3"
    else   # (a hash that couldn't be made counts as "different": the old file is then kept, never lost)
        local a b; a=$($1 sha256sum -- "$2" | cut -d' ' -f1); b=$($1 sha256sum -- "$3" | cut -d' ' -f1)
        [ -n "$a" ] && [ "$a" = "$b" ]
    fi
}
while [ -z "${SKIP_FILES:-}" ] && IFS=$'\t' read -r member dest mode root cat; do
    [ "$cat" = reference ] && continue             # /etc/fstab: only the missing lines are added (step 4)
    src="$X/$member"; [ -f "$src" ] || continue
    # files from another home folder (new username): fix the paths inside text files
    # (secrets: only the saved settings copies — never a password or key file)
    if [ -n "$OLDHOME" ] && [ "$OLDHOME" != "$HOME" ] && { [[ "$cat" != secrets && "$cat" != sshkeys ]] || [[ "$cat" == secrets && "$dest" == *.json ]]; } && grep -Iq . "$src" 2>/dev/null; then
        # whole folder names only: /home/alex must not turn /home/alexander into /home/<new>ander; a server's own /home/alex stays
        H remap "$src" || { BADF+=("$dest"); continue; }
    fi
    # timers and services that run backupmanager's own Python: until the app has been opened once here, that
    # Python doesn't exist yet — use the system's python3 so they work right away
    VPY="$HOME/.config/backupmanager/venv/bin/python3"
    if [[ "$cat" != secrets && "$cat" != sshkeys ]] && [ ! -x "$VPY" ] && grep -qF "$VPY" "$src" 2>/dev/null; then
        sed -i "s#${VPY}#$(command -v python3 || echo /usr/bin/python3)#g" "$src"
    fi
    # your own add-ons come back, but not their approvals: each is shown and asked about again in the app (a changed
    # archive could otherwise bring one that runs as you, approved without asking)
    if [ "$dest" = "$HOME/.config/backupmanager/state.json" ]; then
        # (and this computer's own update trust stays — the signing key it trusts, the add-on versions it took — as the
        # app's restore does: an older archive must never quietly drop the key)
        python3 -I -c 'import json,os,sys; p,cur=sys.argv[1:3]; d=json.load(open(p)); d.get("local_plugins") and d.update(local_plugins={})
o={}
try: o=json.load(open(cur)) if os.path.isfile(cur) else {}
except Exception: o={}
o=o if isinstance(o,dict) else {}
for k in ("update_signer","addon_updates"):
    d.pop(k,None)
    if k in o: d[k]=o[k]
json.dump(d, open(p, "w"), indent=2)' "$src" "$dest" 2>/dev/null \
            || { warn "Couldn't read the saved settings to clear the add-on approvals - state.json left out; set it up again in the app."; continue; }
        [ ! -s "$dest" ] || H keep "$dest" 2>/dev/null || warn "The settings that were here can't be read: jobs made since that backup aren't carried over (they stay in state.json.before-restore-$STAMP)."
    fi
    if [ "$dest" = "$HOME/.config/backupmanager/state.json" ] && grep -q '"_secrets_left_out": true' "$src" 2>/dev/null; then
        # (the app puts this computer's own passwords and logins back when it restores; this kit can't — said, and
        # the settings you had stay beside as *.before-restore-*)
        warn "These settings were saved without passwords and logins: open backupmanager and use Restore there to keep this computer's own, or enter them again (your old settings stay beside as state.json.before-restore-$STAMP)."
    fi
    if [ "$root" = 1 ]; then
        # Backrest's passwords and settings: the folder itself must stay root-only too
        case "$dest" in /etc/backupmanager/backrest/*) asroot install -d -m 700 /etc/backupmanager/backrest ;; esac
        put_back 1 "$src" "$dest" "$mode" || { BADF+=("$dest"); continue; }
    else
        put_back "" "$src" "$dest" "$mode" || { BADF+=("$dest"); continue; }
    fi
    NF=$((NF+1))
done <<<"$FILES"
if [ ${#BADF[@]} -gt 0 ]; then
    warn "${#BADF[@]} file(s) could NOT be put back (is the disk full? df -h) - what was there before is unchanged:"
    printf '      %s\n' "${BADF[@]}" | head -n 20
fi
settle() {   # what was put back is on the disk before anything that uses it is turned on
    local E; [ "$DRY" = 1 ] && return 0
    E=$(D settle "$HOME" $([ "$NROOT" = 0 ] || echo /etc /usr/local)) && return 0
    warn "Not safely on the disk: $E"; NOTDONE+=("a disk didn't take everything: $E"); return 1
}
[ -n "$AGAIN" ] || [ -n "${SKIP_FILES:-}" ] || settle
[ -n "$AGAIN" ] && ok "Left as they are." || ok "$NF file(s) $([ "$DRY" = 1 ] && echo "would be ")put back$([ $KEPT -gt 0 ] && echo " — $KEPT different file(s) kept as *.before-restore-$STAMP")."
[ -d "$HOME/.ssh" ] && run chmod 700 "$HOME/.ssh"

# ---------- 4. fstab and crontab ----------
# (a restored crontab only runs with the cron service running — Debian starts it on its own; Arch, Fedora and
# openSUSE don't)
cron_on() {
    command -v systemctl >/dev/null 2>&1 || return 0
    local s
    for s in cron crond cronie; do
        systemctl list-unit-files "$s.service" >/dev/null 2>&1 && systemctl cat "$s.service" >/dev/null 2>&1 && {
            systemctl is-active --quiet "$s" || asroot systemctl enable --now "$s" >/dev/null 2>&1 || true
            return 0
        }
    done
    return 0
}
cron_set() {   # cron_set user|root TAG LINES: the lines that end in TAG ("" = none of them) go, LINES come after what's left
    local C NEW RC=0 S=""; [ "$1" = root ] && S="$SUDO"
    C=$($S crontab -l 2>"$WORK/ct-err") || RC=$?
    if [ $RC -ne 0 ] && ! grep -qi "no crontab" "$WORK/ct-err"; then warn "Couldn't read the $1 crontab - left as it is.${3:+ Add this by hand:}"; [ -n "$3" ] && say "$3"; return 1; fi
    NEW="$C"; [ -n "$2" ] && NEW=$(awk -v t="$2" '{ x=$0; sub(/[ \t]+$/, "", x); if (length(x) < length(t) || substr(x, length(x)-length(t)+1) != t) print }' <<<"$C")
    [ -n "$3" ] && NEW="${NEW:+$NEW$'\n'}$3"
    [ "$NEW" = "$C" ] && return 0
    [ "$DRY" = 1 ] && { say "   would change the $1 crontab: ${3:-without $2}"; return 0; }
    # (written by the same account it was read from, or not at all)
    if printf '%s\n' "$NEW" > "$WORK/ct-new" && $S crontab - < "$WORK/ct-new"; then ok "$1 crontab updated."; cron_on; return 0; fi
    warn "Couldn't update the $1 crontab."; return 1
}
cron_line() {   # cron_line user|root ID → the line that runs this sync there now
    local S=""; [ "$1" = root ] && S="$SUDO"
    $S crontab -l 2>/dev/null | grep -E "# backupmanager-sync:${2}[[:space:]]*$" | head -n 1
}
step "4. /etc/fstab and crontab (only lines that are missing)"
fstab_out() {   # fstab_out LINE: the line just added goes out again
    local f t; f=$(readlink -f /etc/fstab) || return 1
    t="$f.restoring-$STAMP"
    # shellcheck disable=SC2024
    L="$1" LC_ALL=C awk '{ a[NR]=$0; if ($0 == ENVIRON["L"]) n=NR } END { for (i=1; i<=NR; i++) if (i != n) print a[i]; exit !n }' < <($SUDO cat "$f") > "$WORK/fstab-new" &&
        [ -s "$WORK/fstab-new" ] && $SUDO cp -p "$f" "$t" && $SUDO tee "$t" < "$WORK/fstab-new" >/dev/null && same "$SUDO" "$WORK/fstab-new" "$t" && $SUDO mv -f "$t" "$f" && return 0
    $SUDO rm -f "$t" 2>/dev/null
    return 1
}
fstab_mount() {   # fstab_mount add|later: these lines, now. (later: only looked at) What doesn't work never stays in /etc/fstab, where it could stop the next start
    local how mp line m
    while LC_ALL=C read -r how mp line; do
        [ "$how" = "$1" ] || continue
        m=${mp//\\040/ }; m=${m//\\011/$'\t'}; m=${m//\\012/$'\n'}; m=${m//\\134/\\}
        if [ "$DRY" = 1 ]; then asroot mkdir -p "$m"; continue; fi
        if [ "$(H ready "$how" "$line" "${BADMP[@]}")" = yes ]; then
            asroot mkdir -p "$m"
            [ "$how" = later ] && continue
            mountpoint -q "$m" && continue
            asroot mount "$m" </dev/null && continue
        fi
        BADMP+=("$m")
        if [ "$(H keeps "$line")" = yes ]; then
            warn "Couldn't mount $m (sudo mount \"$m\" says why). Its line stays in /etc/fstab: it can't stop this computer from starting."
            awk '("," $4 ",") ~ /,noauto,/ { exit 1 }' <<<"$line" && NOTDONE+=("$m couldn't be mounted")
        elif fstab_out "$line"; then
            warn "Couldn't mount $m, so its line was taken out of /etc/fstab again (it could stop the next start of this computer):"; say "    $line"
            NOTDONE+=("$m couldn't be mounted: its line isn't in /etc/fstab (run this again when what it needs is here)")
        else
            warn "Couldn't mount $m, and its line couldn't be taken out of /etc/fstab. TAKE IT OUT YOURSELF before you restart this computer, or it may not start:"; say "    $line"
            NOTDONE+=("TAKE THIS LINE OUT of /etc/fstab before a restart: $line")
        fi
    done <<<"$TAB"
}
FSTAB=$(find "$X/files/root/etc" -maxdepth 1 -name fstab 2>/dev/null | head -n 1)
if [ -n "$FSTAB" ]; then
    TAB=$(H fstab "$FSTAB" /etc/fstab "$WORK") || { warn "Couldn't compare the old /etc/fstab with this one: no line was added."; TAB="?"; NOTDONE+=("the old /etc/fstab couldn't be compared with this one"); }
    lines() { sed -n "s/^$1 [^ ]* /    /p" <<<"$TAB"; }
    if [ -n "$(lines away)" ]; then     # (its line could stop the next start of this computer)
        warn "These were in the old /etc/fstab, but their drives aren't connected here - not added (connect them and run this again):"; lines away
        n=$(lines away | awk '("," $4 ",") !~ /,noauto,/ { n++ } END { print n+0 }')      # (noauto: a CD drive, a disk mounted by hand)
        [ "$n" = 0 ] || NOTDONE+=("$n line(s) of the old /etc/fstab: their drives aren't connected")
    fi
    if [ -n "$(lines home)" ]; then     # (it would hide the settings just put back - and a home folder that isn't yours could keep you from logging in)
        warn "These were in the old /etc/fstab, but would be mounted over your home folder or the settings just put back - not added. To have them there again: add them yourself (man fstab), restart, and run this script again."; lines home
    fi
    if [ -n "$(lines system)" ]; then
        warn "These were in the old /etc/fstab, but hold the old computer's own system - not added:"; lines system
    fi
    if [ -n "$(lines add)$(lines later)" ]; then
        say "These mounts were in the old /etc/fstab but aren't in this one:"; lines add; lines later
        [ -n "$(lines later)" ] && { say "Of these, only mounted from the next start on (that place is in use now):"; lines later; }
        if ask "Add them to /etc/fstab (the current file is kept as /etc/fstab.before-restore-$STAMP) and mount them now?" y; then
            if [ -e /etc/fstab ] && ! asroot cp -p /etc/fstab "/etc/fstab.before-restore-$STAMP"; then
                warn "Couldn't keep a copy of /etc/fstab: nothing was added to it."; NOTDONE+=("the lines for /etc/fstab weren't added")
            elif ! printf '\n# added by backupmanager-restore.sh %s\n%s\n' "$STAMP" "$(sed -nE 's/^(add|later) [^ ]* //p' <<<"$TAB")" | asroot tee -a /etc/fstab >/dev/null; then
                warn "Couldn't add them to /etc/fstab: it's put back as it was."; NOTDONE+=("the lines for /etc/fstab weren't added")
                asroot cp -p "/etc/fstab.before-restore-$STAMP" /etc/fstab
            else
                [ "$DRY" = 1 ] || ok "Added."
                asroot systemctl daemon-reload
                # (now: the jobs' folders and copies on them are looked at in step 6)
                BADMP=(); fstab_mount add; fstab_mount later
                [ ${#BADMP[@]} -eq 0 ] || asroot systemctl daemon-reload
            fi
        else
            NOTDONE+=("the mounts of the old /etc/fstab weren't added")
        fi
    elif [ -z "$TAB" ]; then
        ok "Nothing missing in /etc/fstab."
    fi
fi
for who in user root; do
    CT="$X/extra/crontab-$who"
    [ -s "$CT" ] || continue
    if ! command -v crontab >/dev/null 2>&1; then
        need crontab "$([ "$PM" = apt-get ] && echo cron || echo cronie)" || { warn "No crontab here — add these $who lines by hand:"; sed 's/^/    /' "$CT"; continue; }
    fi
    # "no crontab yet" is fine; any other failure (a wrong sudo password, Ctrl-C) skips it: writing back
    # what we read would otherwise replace the whole crontab with just these lines
    if [ "$who" = root ]; then CUR=$($SUDO crontab -l 2>"$WORK/ct-err"); CRC=$?; else CUR=$(crontab -l 2>"$WORK/ct-err"); CRC=$?; fi
    if [ $CRC -ne 0 ]; then
        if grep -qi "no crontab" "$WORK/ct-err" 2>/dev/null; then CUR=""
        else warn "Couldn't read the $who crontab ($(head -c 200 "$WORK/ct-err")) - left as it is. Add these lines by hand:"
             sed 's/^/    /' "$CT"; continue; fi
    fi
    # (another user name: the same whole-folder change as in the files — these lines ran scripts in a home that isn't here)
    if [ -n "$OLDHOME" ] && [ "$OLDHOME" != "$HOME" ]; then
        H remap "$CT" || { warn "Couldn't change the old home folder's path in the $who crontab lines: left out."; continue; }
    fi
    ADD=$(grep -vE '^\s*(#|$)' "$CT" | while IFS= LC_ALL=C read -r l; do grep -qxF -- "$l" <<<"$CUR" || printf '%s\n' "$l"; done)
    # root's crontab: only backupmanager's own sync lines (marked), and only if you say yes — never anything else
    # an archive brings along
    # (the syncs' lines: after their folders were looked at, in step 6)
    grep -F '# backupmanager-sync:' <<<"$ADD" > "$WORK/cron-$who"
    [ "$who" = root ] || [ -n "$AGAIN" ] && ADD="" || ADD=$(grep -vF '# backupmanager-sync:' <<<"$ADD")
    [ -n "$ADD" ] || continue
    say "Missing from the $who crontab:"; say "$ADD" | sed 's/^/    /'
    if ask "Add them?" y; then cron_set "$who" "" "$ADD" || NOTDONE+=("lines for the $who crontab"); else NOTDONE+=("lines for the $who crontab"); fi
done

# ---------- 5. turn things on ----------
step "5. Mount points, mounts and timers (the backup and sync jobs come after a look at their folders)"
if [ -z "$AGAIN" ] && { [ -n "${SKIP_FILES:-}" ] || ! ask "Turn on the timers / mounts / services that were on?" y; }; then
    warn "Skipped: nothing was turned on."; SKIP_UNITS=1
fi
UNITS=""
[ -n "${SKIP_UNITS:-}" ] || UNITS=$(H units) || die "Couldn't read the list of timers: your files are back, but none was turned on. Run this again."
[ -z "${SKIP_UNITS:-}" ] && H mountpoints | while LC_ALL=C read -r mp; do [ -n "$mp" ] && run mkdir -p "$mp"; done
run systemctl --user daemon-reload 2>/dev/null
asroot systemctl daemon-reload 2>/dev/null
ON=0; LATER=(); NEEDAPP=""; declare -A TURNED
[ -f "$HOME/.config/backupmanager/bin/backupmanager.py" ] || NEEDAPP=$(H needapp)
turn_on() {   # turn_on UNIT ROOT
    local unit="$1" sys="$2" miss="" b u
    # (it runs the app's own program, which isn't here yet: every run would fail, and nobody hear of it)
    [ -n "$NEEDAPP" ] && grep -qxF -- "${unit%.*}" <<<"$NEEDAPP" && { LATER+=("$unit"); return 1; }
    # (its own file, or a script it runs, didn't come back: not turned on half)
    for b in "${BADF[@]}"; do
        case "$b" in */"$unit"|*/"${unit%.*}".*) miss="$b" ;; esac
        for u in "/etc/systemd/system/${unit%.*}.service" "$HOME/.config/systemd/user/${unit%.*}.service"; do
            $SUDO grep -qsF -- "$b" "$u" && miss="$b"
        done
    done
    [ -n "$miss" ] && { warn "Not turned on: $unit ($miss couldn't be put back)"; NOTDONE+=("$unit isn't turned on"); return 1; }
    if [ "$sys" = 1 ]; then asroot systemctl enable --now "$unit" >/dev/null 2>&1 && ON=$((ON+1)) || { warn "Couldn't start $unit (sudo systemctl status $unit)"; NOTDONE+=("$unit couldn't be started"); return 1; }
    else run systemctl --user enable --now "$unit" >/dev/null 2>&1 && ON=$((ON+1)) || { warn "Couldn't start $unit (systemctl --user status $unit)"; NOTDONE+=("$unit couldn't be started"); return 1; }; fi
    TURNED[$unit]=1
}
# (root's jobs leave their alerts in this folder, for you: without it they reached nobody)
if grep -q "^backupmanager-outbox-$(id -u)\." <<<"$UNITS"; then
    asroot install -d -m 755 -o root -g root /var/lib/backupmanager /var/lib/backupmanager/outbox
    asroot install -d -m 750 -o root -g "$(id -g)" "/var/lib/backupmanager/outbox/$(id -u)"
fi
# (a backup or sync job, known to the settings or not: a new empty folder backed up or mirrored before its files are back
# would push the good copies out)
is_job() { case "$1" in restic-backup-*|borg-backup-*|kopia-backup-*|tar-backup-*|rclone-sync-*|rclone-sync.*|rclone-copy*|backupmanager-sync-*|backupmanager-backrest-*) return 0 ;; esac; return 1; }
while IFS=$'\t' LC_ALL=C read -r unit sys state; do
    [ "$state" = enabled ] || continue
    # (made for another user number: it would deliver to somebody else here, or to nobody)
    case "$unit" in backupmanager-outbox-"$(id -u)".*) ;; backupmanager-outbox-*) OTHERBOX=1; continue ;; esac
    [ -n "$AGAIN" ] || is_job "$unit" || turn_on "$unit" "$sys"
done <<<"$UNITS"
[ -n "${OTHERBOX:-}" ] && warn "Not turned on: the delivery of alerts from root's jobs (your user number is $(id -u) here, it was another one on the old computer). See the end."
to_disk
[ -n "$AGAIN" ] && ok "Left as they are." || ok "$ON mount(s) / timer(s) / service(s) turned on, as they were."
if command -v loginctl >/dev/null 2>&1 && [ ! -e "/var/lib/systemd/linger/$(id -un)" ]; then
    warn "Timers run while you're logged in. To run them even when you aren't: loginctl enable-linger"
fi

# ---------- 6. every job: its folders, then on or paused ----------
step "6. Your jobs: is everything there?"
JOBS=$(D jobs) || die "Couldn't read your jobs from the saved settings: no backup or sync was turned on. Run this again."
declare -A PLAN WHATIS UNITS_OF KINDOF NOFD WHY FINE
KEYS=(); ONJOBS=0
while IFS=$'\t' LC_ALL=C read -r key kind name what nd us new; do
    [ -n "$key" ] || continue
    [ -n "$new" ] || { [ -n "$AGAIN" ] && ! sed -n '3,$p' "$LAST" | grep -qxF -- "$key"; } || KEYS+=("$key")
    KINDOF[$key]=$kind; WHATIS[$key]="$kind '$name': $what"; NOFD[$key]=$nd; UNITS_OF[$key]=$us
done <<<"$JOBS"
[ ${#KEYS[@]} -gt 0 ] || say "No backup or sync jobs $([ -n "$AGAIN" ] && echo "are paused any more" || echo "in this archive")."
if [ ${#KEYS[@]} -gt 0 ]; then
    say "Each job's folders are compared with its newest copy. Nothing that's there is replaced or deleted."
    [ "$DRY" = 1 ] && say "(A dry run installs and mounts nothing: a job whose program or drive isn't here yet can't be looked at.)"
fi
look() {   # look KEY [N…] → ST, SAID: next to every place it's in (or only those)
    local k="$1" L only; shift
    only="$*"; [ -z "$only" ] && [ -n "$FROM" ] && [ "${KINDOF[$k]}" != sync ] && only=$(D some "$k" "$FROM")
    # shellcheck disable=SC2086
    L=$(D check "$k" $only) || L="error"$'\n'"couldn't look"
    ST=${L%%$'\n'*}; SAID=${L#*$'\n'}; ONLY="$only"
}
# while files come back into a folder, what runs on its own there is off - also after a power cut in the middle: it would back up, or mirror, what's half
declare -A HELDK; HELDU=(); OFF="${LAST%/*}/off"
# (what an earlier run turned off for it, and never got to turn on again)
[ "$DRY" = 1 ] || [ ! -s "$OFF" ] || mapfile -t HELDU < <(sort -u "$OFF")
off() {   # off KEY UNIT ROOT: written down first, then off
    mkdir -p -m 700 "${OFF%/*}" && printf '%s\t%s\t%s\n' "$1" "$2" "$3" >> "$OFF" && sync -- "$OFF"
    HELDK[$1]=1; HELDU+=("$1"$'\t'"$2"$'\t'"$3")
    if [ "$3" = 1 ]; then asroot systemctl disable --now "$2"; else systemctl --user disable --now "$2"; fi >/dev/null 2>&1
}
hold() {
    local k u x
    while IFS= LC_ALL=C read -r k; do
        [ -n "$k" ] && [ -z "${HELDK[$k]:-}" ] || continue
        for u in ${UNITS_OF[$k]:-}; do for x in timer path service; do
            systemctl --user is-enabled --quiet "$u.$x" 2>/dev/null && off "$k" "$u.$x" 0
            systemctl is-enabled --quiet "$u.$x" 2>/dev/null && off "$k" "$u.$x" 1
        done; done
        # (cut off now, the next run turns it on again)
        [ -n "${HELDK[$k]:-}" ] && [ -f "$LAST" ] && { echo "$k" >> "$LAST"; sync -- "$LAST"; }
    done < <(D touching "$1")
}
bring() {   # bring KEY [whole] → true when nothing is missing any more
    local E how="${2:-bring}" bad=""
    if [ "$DRY" = 1 ]; then say "   would bring the missing files back"; return 1; fi
    hold "$1"
    say "   Bringing them back… (this can take long)"
    E=$(D "$how" "$1") || { bad=1; warn "$E"; }
    if [ -n "$bad" ] && [ "$YES" = 0 ] && [[ "$E" == *"root would write through links"* ]]; then
        say "   A folder you moved somewhere else yourself looks like this: then go on. If you don't know these links, something may have put them there."
        agree && { bad=""; E=$(KIT_LINKS=1 D "$how" "$1") || { bad=1; warn "$E"; }; }
    fi
    [ -n "$bad" ] || [ -z "$E" ] || say "$E" | sed 's/^/   /'
    # shellcheck disable=SC2086
    look "$1" $ONLY; say "$SAID" | sed 's/^/   /'
    [ "${KINDOF[$1]}" = sync ] && BACKSYNC=1
    [ -z "$bad" ] && [ "$ST" = ok ] && return 0
    # (it ended with an error: never "whole", whatever it looks like)
    [ -n "$bad" ] && [ "$ST" = ok ] && { ST=unsure; SAID="bringing its files back ended with an error: ${E%%$'\n'*}"; say "   But $SAID"; }
    WHY[$1]=$(grep -v '^whole: \|^  (' <<<"$SAID" | head -n 1)
    return 1
}
agree() { local AG; read -r -p "   Type I agree to continue: " AG </dev/tty || AG=""; [ "$(printf '%s' "$AG" | tr 'A-Z' 'a-z' | xargs)" = "i agree" ] || { say "   Skipped."; return 1; }; }
decide() {   # decide KEY [last] → PLAN[KEY]: on | pause
    local key="$1" r n some
    say ""; say "${B}${WHATIS[$key]}${N}"
    look "$key"; say "$SAID" | sed 's/^/   /'
    # (this rclone can't run it: not on, to fail every time)
    if [ "$DRY" = 0 ] && rclone_old && [ "$(D twoway "$key")" = yes ]; then
        PLAN[$key]=pause; WHY[$key]="it's a two-way sync, and rclone here is too old for it (1.66 or newer: https://rclone.org/downloads/)"; say "   ${WHY[$key]}"; return
    fi
    while :; do
        # (a sync that deletes, and only one of its places was looked at: what only another one has would go)
        if [ "$ST" = ok ] && [ -n "$ONLY" ] && [ "$(D deletes "$key")" = yes ]; then
            say "   This sync deletes on the other side what isn't here: its other places are looked at too."
            look "$key"; say "$SAID" | sed 's/^/   /'
        fi
        if [ "$ST" = ok ]; then PLAN[$key]=on; return; fi
        WHY[$key]=$(grep -v '^whole: \|^  (' <<<"$SAID" | head -n 1)
        PLAN[$key]=pause
        # (a folder that's the copy of another job's, or the other way round: asked again once the others were looked at)
        [ "$ST" = nocopy ] && [ "${2:-}" != last ] && { PLAN[$key]=later; say "   Looked at again after the others."; return; }
        some=0; case "$ST" in part|empty|unsure) some=1 ;; esac
        if [ "$YES" = 1 ] || [ "$DRY" = 1 ]; then
            [ "$DATA" = 1 ] && [ "$ST" != unsure ] && [ "$some" = 1 ] && bring "$key" && PLAN[$key]=on
            [ "$DRY" = 1 ] && [ "$DATA" = 1 ] && [ "$some" = 1 ] && [ "$ST" != unsure ] && PLAN[$key]=on
            return
        fi
        if [ "$some" = 1 ]; then
            if [ "${KINDOF[$key]}" = sync ]; then say "     1) bring them back: the sync the other way round, once - then turn it on (what it replaces is kept in .backupmanager-kept)"
            else say "     1) bring the missing files back, then turn it on"; fi
        fi
        say "     2) leave this job paused"
        say "     3) it's fine as it is: turn it on"
        [ "$some" = 1 ] && [ "${KINDOF[$key]}" != sync ] && say "     4) put EVERY file back as it was in that backup (replaces what's there)"
        [ "${NOFD[$key]}" -gt 1 ] && say "     5) look in one of its ${NOFD[$key]} places only"
        n=2; case "$ST" in part|empty) n=1 ;; esac
        read -r -p "   Number [$n]: " r </dev/tty || r=2
        case "${r:-$n}" in
            1) [ "$some" = 1 ] && bring "$key" ;;      # (whole now: the top of this loop turns it on)
            3) if [ "$ST" != nocopy ] && [ "$(D deletes "$key")" = yes ]; then
                   warn "This sync then DELETES on the other side what isn't here."; agree || continue
               fi
               D fine "$key"; FINE[$key]=1; PLAN[$key]=on; return ;;
            4) if [ "$some" = 1 ] && [ "${KINDOF[$key]}" != sync ]; then
                   warn "This writes the backed-up files over whatever is there now (newer files are replaced)."
                   agree && bring "$key" whole && { PLAN[$key]=on; return; }
               fi ;;
            5) D place "$key" | sed 's/^/       /'
               read -r -p "   Number: " r </dev/tty || r=""
               [[ "$r" =~ ^[0-9]+$ ]] && [ "$r" -ge 1 ] && [ "$r" -le "${NOFD[$key]}" ] && { look "$key" "$r"; say "$SAID" | sed 's/^/   /'; } ;;
            *) return ;;
        esac
    done
}
for key in "${KEYS[@]}"; do decide "$key"; done
for key in "${KEYS[@]}"; do [ "${PLAN[$key]}" = later ] && decide "$key" last; done

# on: its folder gets its own .sync marker back, then its timer / watcher / crontab line. Paused: what would start it stays off
PAUSED=(); PSYNC=(); ONLY=""
MYUNITS="$UNITS"; UNSAFE=""
settle || UNSAFE=1
for key in "${KEYS[@]}"; do
    [ -n "${SKIP_UNITS:-}" ] && { [ "${PLAN[$key]}" = on ] || PAUSED+=("$key"); continue; }
    WASON=0; STARTER=0
    case "${HELDU[*]}" in *"$key"$'\t'*) WASON=1 ;; esac
    # (looked at before another job's files were brought back into its folders, and that went wrong)
    if [ "${PLAN[$key]}" = on ] && [ "$DRY" = 0 ] && [ -z "${FINE[$key]:-}" ]; then
        E=$(D half "$key") || E="couldn't look for files that were only brought back in part"
        [ -z "$E" ] || { PLAN[$key]=pause; WHY[$key]="$E"; }
    fi
    [ "${PLAN[$key]}" = on ] && [ -n "$UNSAFE" ] && { PLAN[$key]=pause; WHY[$key]="a disk of this computer didn't take everything that was written (see above): check it, then run this again"; }
    if [ "${PLAN[$key]}" = on ] && [ -n "$AGAIN" ] && [ "${KINDOF[$key]}" = sync ] && [ "$(D edited "$key")" = yes ]; then
        PLAN[$key]=pause; WHY[$key]="its files are there, but you changed when it runs since that backup - turn it on in backupmanager (Enter on it › ▶ Resume)"; fi
    # (root's own copy of the cloud logins: without it every run of the job fails)
    if [ "${PLAN[$key]}" = on ] && [ "$DRY" = 0 ]; then
        E=$(D rootconf "$key") || { PLAN[$key]=pause; WHY[$key]="$E - open backupmanager › 🩺 Setup Doctor › 🔄 Rewrite All Job Files"; }
    fi
    # (its own .sync marker first: without it the job won't run)
    [ "${PLAN[$key]}" = on ] && [ "$DRY" = 0 ] && {
        if E=$(D marker "$key"); then [ -z "$E" ] || say "$E" | sed 's/^/   /'
        else warn "Couldn't put the .sync marker back for ${WHATIS[$key]}: $E"; fi; }
    while IFS=$'\t' LC_ALL=C read -r unit sys state; do
        [ -n "$unit" ] && [ "$state" = enabled ] || continue
        case " ${UNITS_OF[$key]} " in *" ${unit%.*} "*) ;; *) continue ;; esac
        WASON=1
        [ "${PLAN[$key]}" = on ] && turn_on "$unit" "$sys" && { ONJOBS=$((ONJOBS+1)); STARTER=1; }
    done <<<"$MYUNITS"
    if [ "${KINDOF[$key]}" = sync ]; then
        for who in user root; do
            id="${key#sync:}"; L=$(grep -E "# backupmanager-sync:${id}[[:space:]]*$" "$WORK/cron-$who" 2>/dev/null | head -n 1)
            HAS=$(cron_line "$who" "$id"); [ -n "$L$HAS" ] || continue
            WASON=1
            if [ "${PLAN[$key]}" != on ]; then cron_set "$who" "# backupmanager-sync:$id" ""
            elif cron_set "$who" "# backupmanager-sync:$id" "${L:-$HAS}"; then ONJOBS=$((ONJOBS+1)); STARTER=1; fi
        done
    fi
    for x in "${HELDU[@]}"; do      # (it ran here until its files were brought back)
        IFS=$'\t' read -r k unit sys <<<"$x"
        [ "$k" = "$key" ] && [ "${PLAN[$key]}" = on ] && [ -z "${TURNED[$unit]:-}" ] && turn_on "$unit" "$sys" && { ONJOBS=$((ONJOBS+1)); STARTER=1; }
    done
    [ -n "$AGAIN" ] && [ "${PLAN[$key]}" = on ] && [ "${KINDOF[$key]}" = sync ] && [ "$STARTER$DRY" = 10 ] && D resume "$key"
    # (it ran on its own, and nothing that starts it is here: never counted as "on")
    [ "${PLAN[$key]}" = on ] && [ "$STARTER$DRY" = 00 ] && [ "$(D auto "$key")" = yes ] && {
        PLAN[$key]=pause; WHY[$key]="its files are there, but its timer isn't in this backup or couldn't be started - open backupmanager › 🩺 Setup Doctor › 🔄 Rewrite All Job Files"; }
    if [ "${PLAN[$key]}" != on ]; then
        # (whatever starts it here now, also when the backup didn't know it was on)
        for u in ${UNITS_OF[$key]}; do for ext in timer service path; do
            systemctl --user is-enabled --quiet "$u.$ext" 2>/dev/null && { WASON=1; run systemctl --user disable --now "$u.$ext" >/dev/null 2>&1; }
            systemctl is-enabled --quiet "$u.$ext" 2>/dev/null && { WASON=1; asroot systemctl disable --now "$u.$ext" >/dev/null 2>&1; }
        done; done
        PAUSED+=("$key"); [ "${KINDOF[$key]}" = sync ] && [ "$WASON" = 1 ] && PSYNC+=("$key")
    fi
done
STILLOFF=()
for x in "${HELDU[@]}"; do      # (jobs this run had no other business with, or was told to turn nothing on: they ran, so on again)
    IFS=$'\t' read -r k unit sys <<<"$x"
    [ -n "${WHATIS[$k]:-}" ] && [ -z "${TURNED[$unit]:-}" ] || continue
    case " ${KEYS[*]} " in *" $k "*) [ -n "${SKIP_UNITS:-}" ] && [ "${PLAN[$k]}" = on ] || { [ "${PLAN[$k]}" = on ] || STILLOFF+=("$x"); continue; } ;; esac
    if [ -n "$UNSAFE" ]; then E="a disk of this computer didn't take everything that was written (see above): check it, then run this again"
    else E=$(D half "$k") || E="couldn't look for files that were only brought back in part"; fi
    [ -z "$E" ] && turn_on "$unit" "$sys" && continue
    STILLOFF+=("$x"); WHY[$k]="${E:-its timer could not be started}"
    case " ${PAUSED[*]} " in *" $k "*) ;; *) PAUSED+=("$k") ;; esac
done
if [ "$DRY" = 1 ]; then :; elif [ ${#STILLOFF[@]} -gt 0 ]; then printf '%s\n' "${STILLOFF[@]}" > "$OFF"; else rm -f "$OFF"; fi
[ ${#PSYNC[@]} -gt 0 ] && [ "$DRY" = 0 ] && [ -z "${SKIP_FILES:-}" ] && { D pause "${PSYNC[@]}" || warn "Couldn't note the paused syncs in the settings."; }
to_disk
ORPHAN=$([ -n "$AGAIN" ] || while IFS=$'\t' LC_ALL=C read -r unit sys state; do
    [ "$state" = enabled ] && is_job "$unit" || continue
    for key in "${KEYS[@]}"; do case " ${UNITS_OF[$key]} " in *" ${unit%.*} "*) continue 2 ;; esac; done; echo "$unit"; done <<<"$MYUNITS")
say ""
n=0; for key in "${KEYS[@]}"; do case " ${PAUSED[*]} " in *" $key "*) ;; *) n=$((n+1)) ;; esac; done
[ ${#KEYS[@]} -gt 0 ] && ok "$n of ${#KEYS[@]} job(s) have all their files; $ONJOBS timer(s) / watcher(s) turned on."
[ -n "$ORPHAN" ] && { warn "Not turned on (their jobs aren't in the saved settings, so there's nothing to compare):"; say "$ORPHAN" | sed 's/^/      /'; }
[ "${BACKSYNC:-0}" = 1 ] && say "  (Files that came back from a sync's copy: most such copies hold no permissions and no links. A program or script in there may need: chmod +x FILE)"
if [ ${#PAUSED[@]} -gt 0 ]; then
    if [ "$DRY" = 1 ]; then warn "${#PAUSED[@]} job(s) would stay paused, going by what can be seen now:"
    else warn "${#PAUSED[@]} job(s) are PAUSED - their settings and scripts are back, but nothing starts them:"; fi
    for key in "${PAUSED[@]}"; do say "    • ${WHATIS[$key]}"; say "        ${WHY[$key]:-}"; done
    say "  Run this script again when their drive is connected or their files are back: it looks at these jobs again and turns them on, and leaves your settings as they are."
fi

if [ -n "${OTHERBOX:-}" ]; then
    RJ=$(H rootjobs 2>/dev/null)
    warn "When a job that root runs fails${RJ:+ ($RJ)}, its alert reaches nobody yet: those jobs were made for another user number."
    say "   open backupmanager › 🩺 Setup Doctor › 🔄 Rewrite All Job Files (it asks for your sudo password)."
fi
if H rootjobs 2>/dev/null | grep -qE 'replication|snapshot'; then
    warn "Jobs that root runs ($(H rootjobs)) may need root's own copies of their keys:"
    say "   open backupmanager › 🩺 Setup Doctor › 🔄 Rewrite All Job Files (it asks for your sudo password)."
fi
if [ -n "$(H rebuilt 2>/dev/null)" ]; then
    warn "These root job scripts weren't in the backup (it ran without your password); their timers fail until they're made again:"
    H rebuilt | sed 's/^/   /'
    say "   open backupmanager › 🩺 Setup Doctor › 🔄 Rewrite All Job Files — it writes them from your settings."
fi

if [ ${#LATER[@]} -gt 0 ]; then
    warn "These need the app itself, which is never in a config backup: alerts about overdue backups, config backups, restore tests or monitors. They're off until you open backupmanager once - it turns them on:"
    printf '      %s\n' "${LATER[@]}"
    NOTDONE+=("${#LATER[@]} timer(s) / service(s) that need the app: open backupmanager once")
    [ "$DRY" = 1 ] || { mkdir -p "${LAST%/*}" && printf '%s\n' "${LATER[@]}" > "${LAST%/*}/needs-app"; }
fi
# (which jobs to look at again, when this is run again with the same backup)
if [ "$DRY" = 0 ] && [ ${#BADF[@]} -eq 0 ] && [ -z "${SKIP_FILES:-}${SKIP_UNITS:-}" ]; then
    mkdir -p -m 700 "${LAST%/*}" && { printf '%s\n%s\n' "$SUM" "$(date '+%Y-%m-%d %H:%M')"; [ ${#PAUSED[@]} -eq 0 ] || printf '%s\n' "${PAUSED[@]}"; } > "$LAST.new" && mv -f "$LAST.new" "$LAST"
fi
[ -n "${SKIP_FILES:-}" ] || settle

step "Done"
# (an encrypted disk's header copy came back with the passwords: only needed if that disk won't open any more)
if ls "$HOME/.config/backupmanager"/luks-headers/*.img >/dev/null 2>&1; then
    say "Encryption header copies are in $HOME/.config/backupmanager/luks-headers. Only if an encrypted disk won't open with its right"
    say "password (its header damaged), put its copy back (the name starts with the disk's UUID: lsblk -f shows it):"
    say "    sudo cryptsetup luksHeaderRestore /dev/DISK --header-backup-file $HOME/.config/backupmanager/luks-headers/FILE.img"
fi
if [ ${#BADF[@]} -gt 0 ]; then
    warn "NOT complete: ${#BADF[@]} file(s) couldn't be put back (listed above). Make room, then run this again - it goes on where it stopped."
elif [ "$DRY" = 1 ]; then say "That's what would be done; nothing was changed."
elif [ -n "${SKIP_FILES:-}" ]; then warn "You chose not to put the files back: no settings, scripts or service files came back, and nothing was turned on."
elif [ ${#PAUSED[@]} -gt 0 ] || [ ${#NOTDONE[@]} -gt 0 ] || [ -n "${SKIP_UNITS:-}" ]; then
    warn "Set up again, but not all of it:"
    [ -n "${SKIP_UNITS:-}" ] && say "    • nothing was turned on (you chose that): no timer, mount or service runs yet"
    [ ${#PAUSED[@]} -gt 0 ] && say "    • ${#PAUSED[@]} job(s) are paused (listed above)"
    for n in "${NOTDONE[@]}"; do say "    • $n"; done
else say "Your backups, syncs and mounts are set up again."; fi
say "Check them with:"
say "    systemctl --user list-timers         systemctl --user --failed"
say "Want the app back too?  git clone https://github.com/sudoicezen/backupmanager && python3 backupmanager/backupmanager.py"
[ ${#BADF[@]} -eq 0 ] || exit 1
exit 0
