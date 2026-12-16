# =========================================================================================
# --- CONFIG BACKUP & RESTORE (everything this tool creates or relies on) ---
# =========================================================================================
CFGBAK_FORMAT = 1
CFGBAK_PREFIX = "backupmanager-config-"
CFGBAK_DEFAULT_DIR = HOME / "backupmanager-config-backups"
CFGBAK_REFERENCE_DIR = HOME / "backupmanager-restored-reference"

# (id, label, restored automatically?)
CFGBAK_CATEGORIES: list[tuple[str, str]] = [
    ("app", "backupmanager settings & job list"),
    ("secrets", "Passwords, keys & webhooks (repository passwords, alert webhooks, WireGuard keys, saved copies "
                "of settings)"),
    ("kopia", "Kopia repository connection files"),
    ("rclone", "rclone remotes (rclone.conf)"),
    ("units", "systemd user units (mounts, sync daemon, backup timers)"),
    ("scripts", "Generated scripts in ~/scripts"),
    ("ssh", "SSH client config, known_hosts & authorized_keys"),
    ("sshkeys", "SSH key pairs (private keys!)"),
    ("system", "Jobs root runs: snapshot schedules, Backrest plans, replication (root files)"),
    ("reference", "/etc/fstab (saved for reference, never written back)"),
    ("history", "🗂 Originals & earlier versions of files backupmanager changed"),
]
CFGBAK_CATEGORY_LABEL = dict(CFGBAK_CATEGORIES)
CFGBAK_SENSITIVE = {"secrets", "rclone", "sshkeys", "kopia", "history"}
# Text files whose contents may hold the old home folder path (rewritten if the username changed).
CFGBAK_REMAP_CATS = {"app", "units", "scripts", "kopia", "ssh", "system", "rclone"}



# the program's own files in its settings folder: never backed up, never put back from an archive (an older or changed
# copy there is code the timers or the app would run) — the app writes its own
CFGBAK_PROGRAM_DIRS = ("venv", "modules", "official-plugins", "bin")
# …except the two small helpers restored timers run, which only the app could write again: a restore with the kit
# alone (no backupmanager) must still send alerts (bm-alert.py) and check-ins (bm-checkin.sh — it holds the check-in
# key: filed with the passwords). The app writes its own bm-alert.py over an older one at its next start.
CFGBAK_BIN_KEPT = ("bm-alert.py", "bm-checkin.sh")

def rclone_config_path() -> Path:
    if shutil.which("rclone"):
        try:
            res = subprocess.run(["rclone", "config", "file"], capture_output=True, text=True, timeout=10)
            for line in reversed(res.stdout.splitlines()):
                line = line.strip()
                if line.startswith("/"):
                    return Path(line)
        except Exception:
            pass
    env = os.environ.get("RCLONE_CONFIG")
    if env:
        return Path(env).expanduser()
    return HOME / ".config" / "rclone" / "rclone.conf"


def _portable_path(p: Path) -> str:
    """Home-relative paths are stored as ~/... so a restore works under another username."""
    try:
        return "~/" + str(p.relative_to(HOME))
    except ValueError:
        return str(p)


def _cfgbak_unit_enabled(unit: str, system: bool = False) -> str:
    cmd = ["systemctl"] + ([] if system else ["--user"]) + ["is-enabled", unit]
    try:
        res = subprocess.run(cmd, capture_output=True, text=True, timeout=5)
        return (res.stdout.strip().splitlines() or ["unknown"])[0]
    except Exception:
        return "unknown"


# The standalone restore script (also tools/backupmanager-restore.sh in the repository). It's written next to every
# config backup and inside it, so the setup can be rebuilt with plain bash — backupmanager isn't needed.
RESTORE_KIT_NAME = "backupmanager-restore.sh"
RESTORE_KIT_SH = r'''#!/usr/bin/env bash
# =====================================================================================================
#  backupmanager-restore.sh — rebuild this computer's backups, syncs and mounts from a config backup,
#  WITHOUT backupmanager. Plain bash + standard tools (tar, python3; gpg only for encrypted archives).
#
#    bash backupmanager-restore.sh                      newest backupmanager-config-*.tar.gz[.gpg] next to it
#    bash backupmanager-restore.sh ARCHIVE              a specific archive (local file, or remote:path if rclone
#                                                       is already set up)
#    options:  --yes        don't ask (installs programs, restores settings, enables timers / mounts)
#              --data       also put your DATA back from the newest backup of every job (asks "I agree" first)
#              --dry-run    only show what would be done
#              --from=local | --from=cloud   jobs that back up to several places: restore from a local / USB
#                           drive, or from the cloud (default: the destination you marked as preferred in
#                           backupmanager, else the first one that's connected; without --yes it asks)
#
#  What it does, in order — every step is shown before it runs and can be skipped:
#    1. unpacks the archive (asks for the passphrase if it's encrypted)
#    2. installs the programs the jobs use (rclone, restic, borg, fuse…) with your package manager
#    3. puts every file back: rclone remotes, repository passwords, scripts, systemd units, SSH config & keys,
#       root scripts / units — an existing file that differs is kept as <name>.before-restore-<date>
#    4. adds the fstab lines and crontab lines that are missing (shown first, never replaces the file)
#    5. creates mount points, reloads systemd and turns on the timers / mounts that were on
#    6. (--data, or if you say yes) restores the newest backup of each job to where its files were
#
#  Nothing in here is specific to one computer: it reads everything from the archive. It's written next to
#  every config backup, so it's there when you need it. Source: github.com/sudoicezen/backupmanager
# =====================================================================================================
set -o pipefail
YES=0; DATA=0; DRY=0; ARCHIVE=""; FROM=""
for a in "$@"; do
    case "$a" in
        --yes|-y) YES=1 ;;
        --data) DATA=1 ;;
        --dry-run|-n) DRY=1 ;;
        --from=*) FROM="${a#--from=}" ;;
        -h|--help) sed -n '2,29p' "$0"; exit 0 ;;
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
    read -r -p "$1 [$([ "$def" = y ] && echo Y/n || echo y/N)] " r </dev/tty || r=""
    r="${r:-$def}"; [[ "$r" =~ ^[Yy] ]]
}
run()  { if [ "$DRY" = 1 ]; then say "   would run: $*"; else "$@"; fi; }
SUDO=""; [ "$(id -u)" = 0 ] || SUDO="sudo"
asroot() { if [ "$DRY" = 1 ]; then say "   would run as root: $*"; else $SUDO "$@"; fi; }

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
    ARCHIVE=$(ls -1t "$HERE"/backupmanager-config-*.tar.gz* "$PWD"/backupmanager-config-*.tar.gz* \
              "$HOME"/backupmanager-config-backups/backupmanager-config-*.tar.gz* 2>/dev/null | head -n 1)
    [ -n "$ARCHIVE" ] || die "No backupmanager-config-*.tar.gz found next to this script — pass the archive's path."
fi
WORK=$(mktemp -d /tmp/bm-restore-XXXXXX) || die "mktemp failed"
chmod 700 "$WORK"
trap 'rm -rf "$WORK"' EXIT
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
    gpg --quiet --pinentry-mode loopback --no-symkey-cache -o "$WORK/config.tar.gz" -d "$ARCHIVE" </dev/tty || die "Couldn't decrypt (wrong passphrase?)."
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
def ere(s):   # grep -E: escape only what's special there (re.escape's "\-" makes newer grep warn)
    return "".join("\\" + c if c in "[].()*+?{}|^$\\" else c for c in s)
def no_login(u):   # an address as shown: rest:https://user:pw@host/x → rest:https://host/x
    import re
    return re.sub(r"^((?:[a-z0-9+]+:)?[a-z0-9+]+://)[^/\s]*@", r"\1", u or "", flags=re.I)
def uri_file(u, n):   # an address with a login: given to restic in a file of the kit's own (private) folder
    p = os.path.join(os.path.dirname(os.path.abspath(X)), f"uri-{n}")
    fd = os.open(p, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
    with os.fdopen(fd, "w") as fh:
        fh.write(u + "\n")
    return p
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
              "backupmanager-drill-", "backupmanager-disk-health", "rclone-sync-", "backupmanager-replicate-",
              "backupmanager-outbox-")
def under(p, base): return p == base or p.startswith(base.rstrip("/") + "/")
import re
STORED = re.compile(r"\d{8}-\d{6}-[0-9a-f]{10}(-\d+)?")   # (a saved version's name in 🗂 file history)
SSHKEY = re.compile(rb"\s*(-----BEGIN [A-Z0-9 ]*PRIVATE KEY-----|PuTTY-User-Key-File-\d|Bag Attributes|"
                    rb"---- BEGIN SSH2 PUBLIC KEY ----|(ssh|ecdsa|sk-ssh|sk-ecdsa)-\S+ AAAA)")
def allowed(cat, p):   # (the same rules as backupmanager's own restore: _cfgbak_allowed_dest)
    d, n = os.path.dirname(p), os.path.basename(p)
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
        return (d == HOME + "/scripts" and n.endswith(".sh")) or \
            (n.startswith("rclone-sync-") and n.endswith(".sh") and under(p, HOME))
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
            n.endswith(".sh") or (n.startswith("backupmanager-drill-") and n.endswith(".py")))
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
        print("\t".join([m, p, oct((mode & 0o777) or 0o600)[2:], "1" if root else "0", f.get("cat","")]))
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
elif cmd == "tools":
    st = state(); names = {os.path.basename(f["path"]) for f in man["files"]}
    need = set()
    if any(n == "rclone.conf" for n in names) or st.get("mounts") or st.get("syncs"): need.add("rclone")
    if st.get("restic_jobs") or st.get("backrest_jobs"): need.add("restic")
    eng = {j.get("engine","borg") for j in st.get("backup_jobs",[])}
    need |= eng & {"borg", "kopia"}
    if st.get("mounts"): need.add("fuse")
    if any(s.get("tool") == "rsync" for s in st.get("syncs",[])): need.add("rsync")
    print(" ".join(sorted(need)))
elif cmd == "twoway":   # any two-way sync (they need rclone 1.66+)
    print("yes" if any(s.get("mode") == "bisync" for s in state().get("syncs", [])) else "")
elif cmd == "mountpoints":
    for m in state().get("mounts", []):
        if m.get("mount_point"): print(real(m["mount_point"]) if m["mount_point"].startswith("~") else m["mount_point"])
elif cmd == "datajobs":   # one line per (job, destination): key kind name what n repo label ok pref cmd
    import re
    st = state()
    def q(s): return shlex.quote(str(s))
    def slug(t): return (re.sub(r"[^A-Za-z0-9_-]+", "-", t or "").strip("-_").lower()[:48].strip("-_") or "repo")
    def where(loc):
        s = loc[7:] if loc.startswith("rclone:") else loc
        if s.startswith(("/", "~")):
            p = real(s) if s.startswith("~") else s
            ok = os.path.exists(p)
            kind = "USB / external drive" if p.startswith(("/media/", "/run/media/", "/mnt/")) else "local disk"
            return kind + ("" if ok else " (not connected)"), ok, True
        if s.startswith(("sftp:", "ssh://", "rest:")):
            return "server", True, False
        return "cloud: " + s.split(":", 1)[0], True, False
    def find_crumb(cid):
        """A USB drive / disk that's mounted somewhere else now: look for its breadcrumb file."""
        for root in ("/media", "/run/media", "/mnt", "/srv", HOME):
            for dp, ds, fs in os.walk(root):
                if dp.count("/") - root.count("/") >= 5:
                    ds[:] = []
                ds[:] = [d for d in ds if d not in (".cache", "node_modules", ".git", "data", "keys", "snapshots")]
                if ".backupmanager-crumb.json" in fs:
                    try:
                        if json.load(open(os.path.join(dp, ".backupmanager-crumb.json"))).get("id") == cid:
                            return dp
                    except Exception:
                        pass
        return None
    def emit(kind, j, repos, cmdf, what):
        pref = j.get("restore_pref") if isinstance(j.get("restore_pref"), int) else 0
        crumbs = {c.get("path"): c.get("id") for c in j.get("crumbs") or []}
        for i, r in enumerate(repos, 1):
            rp = real(r["repo"]) if r["repo"].startswith("~") else r["repo"]
            moved = ""
            if rp.startswith("/") and not os.path.exists(rp) and crumbs.get(rp):
                hit = find_crumb(crumbs[rp])
                if hit:
                    r = dict(r, repo=hit)
                    moved = f" — found by its breadcrumb (was {rp})"
            label, ok, local = where(r["repo"])
            label += moved
            off = r.get("disabled") or (r.get("d") or {}).get("disabled") or (i == 1 and "d" not in r and j.get("disabled"))
            if off:
                label += " — switched off: may be old"
            print("\t".join([f"{kind}:{j['name']}", kind, j.get("plan_id") or j["name"], what, str(i), r["repo"],
                             label, ("2" if off else "1") if ok else "0", "1" if i == pref else "0", "1" if local else "0",
                             cmdf(i, r)]))
    for j in st.get("restic_jobs", []):
        jt = j.get("tag") or j["name"]   # a renamed job keeps its old tag
        repos = [{"repo": j["repo"], "password_file": j.get("password_file"), "tag": jt,
                  "env_file": j.get("env_file", "")}] + list(j.get("extra_repos") or [])
        srcs = j.get("sources") or [j.get("source", "")]
        def c(i, r, j=j, jt=jt):
            tag = jt if r.get("mode") == "copy" else (r.get("tag") or j["name"])
            pf = real(r.get("password_file") or f"~/.config/backupmanager/restic-secrets/{j['name']}.pass")
            login = f"set -a; . {q(real(r['env_file']))}; set +a; " if r.get("env_file") else ""   # rest-server login
            # (this computer's, not another's — or the host a converted plan's snapshots carry, as the job's own script)
            hn = (j.get("host") if i == 1 or r.get("mode") == "copy" else r.get("host")) or man.get("hostname")
            host = f" --host {q(hn)}" if hn else ""
            return f"{login}RESTIC_PASSWORD_FILE={q(pf)} restic -r {q(r['repo'])} restore latest --tag {q(tag)}{host} --target /"
        emit("restic", j, repos, c, ", ".join(srcs) or "-")
    for j in st.get("backup_jobs", []):
        eng = j.get("engine", "borg"); srcs = j.get("sources") or [j.get("source", "")]
        repos = [{"repo": j["repo"], "password_file": j.get("password_file"), "tag": j.get("tag", "")}] + \
            list(j.get("extra_repos") or [])
        def c(i, r, j=j, eng=eng, srcs=srcs):
            pf = real(r.get("password_file") or j.get("password_file") or
                      f"~/.config/backupmanager/restic-secrets/{j['name']}.pass")
            if eng == "borg":
                pre = r.get("tag") or j["name"]
                return (f"export BORG_PASSCOMMAND={q('cat ' + shlex.quote(pf))} BORG_RELOCATED_REPO_ACCESS_IS_OK=yes; "
                        f"A=$(borg list --short {q(r['repo'])} | grep -E {q('^' + ere(pre) + '-[0-9]{4}-[0-9]{2}-[0-9]{2}T')} | tail -n 1); "
                        f"[ -n \"$A\" ] && cd / && borg extract --list {q(r['repo'])}::\"$A\"")
            if eng == "kopia":
                base = os.path.join(HOME, ".config/backupmanager/kopia")
                # (the name the jobs use — kopia_config_path in the app; a config backup from before 2026.12.10.172
                # has the older one: whichever is there)
                import hashlib
                if i == 1:
                    new = os.path.join(base, f"{j['name']}--main-{hashlib.sha256(r['repo'].encode()).hexdigest()[:12]}.config")
                    cfg = new if os.path.exists(new) or not os.path.exists(os.path.join(base, j["name"] + ".config")) \
                        else os.path.join(base, j["name"] + ".config")
                else:
                    cfg = os.path.join(base, f"{j['name']}--{slug(r['repo'])}.config")
                # every folder counts: one that fails makes the whole restore report a problem
                newest = lambda s: (f"$(kopia --config-file {q(cfg)} snapshot list {q(s)} --json 2>/dev/null | "
                                    "python3 -c 'import json,sys; d=json.load(sys.stdin); print(d[-1][\"id\"] if d else \"\")' 2>/dev/null)")
                # (made under another user name: its backups are listed under the old home folder)
                OLD = man.get("home") or HOME
                was = lambda s: OLD + s[len(HOME):] if s.startswith(HOME + "/") else s
                return f"export KOPIA_PASSWORD=\"$(cat {q(pf)})\"; RC=0; " + "".join(
                    f"ID={newest(s)}; [ -n \"$ID\" ] || ID={newest(was(s))}; "
                    f"{{ [ -n \"$ID\" ] && kopia --config-file {q(cfg)} snapshot restore \"$ID\" {q(s)}; }} || RC=1; " for s in srcs) + "exit $RC"
            pre = r.get("tag") or j["name"]
            # nothing is restored automatically for tar: say how, and don't report it as restored
            return (f"echo 'tar job: nothing was restored — extract the newest {pre}-*.tar* from {r['repo']} by hand "
                    f"(tar -xpf FILE -C {q(os.path.dirname(srcs[0].rstrip('/')) or '/') if len(srcs) == 1 else '/'}; .zst: zstd -d, .gpg: gpg -d first)'; exit 3")
        emit(eng, j, repos, c, ", ".join(srcs) or "-")
    for j in st.get("backrest_jobs", []):
        dests = [j] + list(j.get("merged_plans") or [])   # a merged plan: every destination can be the source
        def c(i, r, j=j):
            d = r["d"]
            sec = f"/etc/backupmanager/backrest/{d['name']}"
            # (its plan tag AND its created-by one, as its own retention does — another computer's Backrest can share
            # the repository and the hostname "backrest")
            tgs = [str(t) for t in d.get("tags") or []]
            pt = next((t for t in tgs if t.startswith("plan:")), tgs[0] if tgs else "")
            by = next((t for t in tgs if t.startswith("created-by:")), "")
            tag = f"{pt},{by}" if pt and by and "," not in pt + by else pt
            # (each entry split like a shell, as Backrest does — this kit runs without backupmanager)
            def split(f):
                try:
                    return shlex.split(str(f))
                except ValueError:      # (a stray quote: as it was — never the end of the whole list)
                    return [str(f)]
            flags = " ".join(q(x) for f in d.get("repo_flags") or [] for x in split(f))
            # the address: root's own copy (.repo) when there is one, else a private file — never on a command line
            uf = uri_file(d["uri"], f"{d['name']}-{i}") if no_login(d["uri"]) != d["uri"] else ""
            setup = (f"set -a; [ -f {q(sec + '.env')} ] && . {q(sec + '.env')}; set +a; "   # S3 / B2 keys etc.
                     # (they never decide the password, the repository or the cache: set below, as root's scripts do)
                     + "unset RESTIC_PASSWORD RESTIC_PASSWORD_COMMAND RESTIC_REPOSITORY RESTIC_REPOSITORY_FILE RESTIC_CACHE_DIR; "
                     + (f"export RCLONE_CONFIG={q(d['rclone_conf'])}; " if d.get("rclone_conf") else "")
                     + f"export RESTIC_PASSWORD_FILE={q(sec + '.pass')}; "
                     + f"if [ -f {q(sec + '.repo')} ]; then export RESTIC_REPOSITORY_FILE={q(sec + '.repo')}; "
                     + (f"else export RESTIC_REPOSITORY_FILE={q(uf)}; fi; " if uf else
                        f"else export RESTIC_REPOSITORY={q(d['uri'])}; fi; "))
            base = f"restic {flags}".replace("  ", " ")
            maps = d.get("maps") or j.get("maps") or []
            if d.get("real_paths") or j.get("real_paths") or not maps:
                inner = f"{base} restore latest --host {q(d.get('host', ''))} --tag {q(tag)} --target /"
            else:
                inner = "RC=0; " + "".join(f"{base} restore latest:{q(m['snap'])} --host {q(d.get('host', ''))} "
                                           f"--tag {q(tag)} --target {q(m['host'])} || RC=1; " for m in maps) + "exit $RC"
            return "sudo bash -c " + q(setup + inner)
        emit("backrest", j, [{"repo": no_login(d["uri"]), "d": d} for d in dests], c,
             ", ".join(m["host"] for m in j.get("maps", [])) or ", ".join(j.get("paths", [])))
PY
H() { python3 "$WORK/h.py" "$X" "$@"; }
H info
ask "Rebuild this computer's backup setup from it?" y || exit 0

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
            fuse) command -v fusermount3 >/dev/null 2>&1 || command -v fusermount >/dev/null 2>&1 || pkg_install fuse3 ;;
        esac
    done
    ok "Programs checked (anything that failed is listed above)."
fi
# (restic repositories made by restic 0.14 or newer (compressed, the default since) can't be opened by older ones —
# an older rescue system's package can be too old; the program from restic's own site works anywhere)
# (two-way syncs need rclone 1.66+; Debian's and Ubuntu's own packages are older — rclone's site has a current one)
CV=$(rclone version 2>/dev/null | sed -n 's/^rclone v\([0-9]*\)\.\([0-9]*\).*/\1 \2/p')
read -r CV1 CV2 <<< "${CV:-9 99}"
if [ "$CV1" -eq 1 ] && [ "$CV2" -lt 66 ] && [ -n "$(H twoway 2>/dev/null)" ]; then
    warn "rclone here is $(rclone version | head -n 1 | cut -d' ' -f2) — two-way syncs need 1.66 or newer. Get a current one from https://rclone.org/downloads/ (its .deb / .rpm — check it against the SHA256SUMS published next to it first)"
fi
RV=$(restic version 2>/dev/null | sed -n 's/^restic \([0-9]*\)\.\([0-9]*\).*/\1 \2/p')
read -r RV1 RV2 <<< "${RV:-9 9}"
if [ "$RV1" -eq 0 ] && [ "$RV2" -lt 14 ]; then
    warn "restic here is $(restic version | cut -d' ' -f2) — too old to open repositories made by restic 0.14 or newer. Get a current one: https://github.com/restic/restic/releases (one file: unpack it, make it executable, put it in /usr/local/bin)"
fi

# ---------- 3. files ----------
step "3. Settings, passwords, scripts and service files"
H files >/dev/null   # (shows any file refused)
NROOT=$(H files 2>/dev/null | awk -F'\t' '$4 == 1 && $5 != "reference"' | wc -l)
ask "Put back $(H files 2>/dev/null | awk -F'\t' '$5 != "reference"' | wc -l) file(s)$([ "$NROOT" -gt 0 ] && echo " ($NROOT of them as root)")?" y || { warn "Skipped: nothing was put back."; SKIP_FILES=1; }
OLDHOME=$(H oldhome)
NF=0; KEPT=0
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
        # whole folder names only: /home/alex must not turn /home/alexander into /home/<new>ander
        sed -i -E "s#${OLDHOME}(/|\"|'|:|;|[[:space:]]|$)#${HOME}\1#g" "$src"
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
    fi
    if [ "$dest" = "$HOME/.config/backupmanager/state.json" ] && grep -q '"_secrets_left_out": true' "$src" 2>/dev/null; then
        # (the app puts this computer's own passwords and logins back when it restores; this kit can't — said, and
        # the settings you had stay beside as *.before-restore-*)
        warn "These settings were saved without passwords and logins: open backupmanager and use Restore there to keep this computer's own, or enter them again (your old settings stay beside as state.json.before-restore-$STAMP)."
    fi
    if [ "$root" = 1 ]; then
        if $SUDO test -f "$dest" && ! same "$SUDO" "$src" "$dest"; then asroot cp -p "$dest" "$dest.before-restore-$STAMP"; KEPT=$((KEPT+1)); fi
        # Backrest's passwords and settings: the folder itself must stay root-only too
        case "$dest" in /etc/backupmanager/backrest/*) asroot install -d -m 700 /etc/backupmanager/backrest ;; esac
        asroot install -D -m "$mode" "$src" "$dest"
    else
        if [ -f "$dest" ] && ! same "" "$src" "$dest"; then run cp -p "$dest" "$dest.before-restore-$STAMP"; KEPT=$((KEPT+1)); fi
        run install -D -m "$mode" "$src" "$dest"
    fi
    NF=$((NF+1))
done < <(H files 2>/dev/null)
ok "$NF file(s) put back$([ $KEPT -gt 0 ] && echo " — $KEPT different file(s) kept as *.before-restore-$STAMP")."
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
step "4. /etc/fstab and crontab (only lines that are missing)"
FSTAB=$(find "$X/files/root/etc" -maxdepth 1 -name fstab 2>/dev/null | head -n 1)
if [ -n "$FSTAB" ]; then
    MISSING=$(grep -vE '^\s*(#|$)' "$FSTAB" | while IFS= read -r l; do
        set -- $l; [ -n "$2" ] || continue
        [ "$2" = / ] || [ "$2" = /boot ] || [ "$2" = /boot/efi ] || [ "$2" = none ] || [ "$3" = swap ] && continue
        grep -qE "^[^#]*[[:space:]]$(printf '%s' "$2" | sed 's/[.[\*^$/]/\\&/g')[[:space:]]" /etc/fstab || printf '%s\n' "$l"
    done)
    if [ -n "$MISSING" ]; then
        say "These mounts were in the old /etc/fstab but aren't in this one:"; say "$MISSING" | sed 's/^/    /'
        warn "Disks are matched by UUID / LABEL — check the devices exist here (lsblk -f) before adding them."
        if ask "Add them to /etc/fstab (the current file is kept as /etc/fstab.before-restore-$STAMP)?" n; then
            asroot cp -p /etc/fstab "/etc/fstab.before-restore-$STAMP"
            printf '\n# added by backupmanager-restore.sh %s\n%s\n' "$STAMP" "$MISSING" | asroot tee -a /etc/fstab >/dev/null
            say "$MISSING" | awk '{print $2}' | while read -r mp; do asroot mkdir -p "$mp"; done
            asroot systemctl daemon-reload
            ok "Added. They mount at the next start, or now with: sudo mount -a"
        fi
    else
        ok "Nothing missing in /etc/fstab."
    fi
fi
for who in user root; do
    CT="$X/extra/crontab-$who"
    [ -s "$CT" ] || continue
    if ! command -v crontab >/dev/null 2>&1; then
        need crontab cron || need crontab cronie || { warn "No crontab here — add these $who lines by hand:"; sed 's/^/    /' "$CT"; continue; }
    fi
    # "no crontab yet" is fine; any other failure (a wrong sudo password, Ctrl-C) skips it: writing back
    # what we read would otherwise replace the whole crontab with just these lines
    if [ "$who" = root ]; then CUR=$($SUDO crontab -l 2>"$WORK/ct-err"); CRC=$?; else CUR=$(crontab -l 2>"$WORK/ct-err"); CRC=$?; fi
    if [ $CRC -ne 0 ]; then
        if grep -qi "no crontab" "$WORK/ct-err" 2>/dev/null; then CUR=""
        else warn "Couldn't read the $who crontab ($(head -c 200 "$WORK/ct-err")) - left as it is. Add these lines by hand:"
             sed 's/^/    /' "$CT"; continue; fi
    fi
    ADD=$(grep -vE '^\s*(#|$)' "$CT" | while IFS= read -r l; do grep -qxF -- "$l" <<<"$CUR" || printf '%s\n' "$l"; done)
    # root's crontab: only backupmanager's own sync lines (marked), and only if you say yes — never anything else
    # an archive brings along
    [ "$who" = root ] && ADD=$(grep -F '# backupmanager-sync:' <<<"$ADD")
    [ -n "$ADD" ] || continue
    say "Missing from the $who crontab:"; say "$ADD" | sed 's/^/    /'
    if ask "Add them$([ "$who" = root ] && echo " to root's crontab")?" "$([ "$who" = root ] && echo n || echo y)"; then
        if [ "$who" = root ]; then { [ -n "$CUR" ] && printf '%s\n' "$CUR"; printf '%s\n' "$ADD"; } | asroot crontab -
        else { [ -n "$CUR" ] && printf '%s\n' "$CUR"; printf '%s\n' "$ADD"; } | run crontab -; fi \
            && { ok "$who crontab updated."; cron_on; } || warn "Couldn't update the $who crontab."
    fi
done

# ---------- 5. turn things on ----------
step "5. Mount points, timers and mounts"
if [ -n "${SKIP_FILES:-}" ] || ! ask "Turn on the timers / mounts / services that were on?" y; then
    warn "Skipped: nothing was turned on."; SKIP_UNITS=1
fi
[ -z "${SKIP_UNITS:-}" ] && H mountpoints | while read -r mp; do [ -n "$mp" ] && run mkdir -p "$mp"; done
run systemctl --user daemon-reload 2>/dev/null
asroot systemctl daemon-reload 2>/dev/null
ON=0
while IFS=$'\t' read -r unit sys state; do
    [ "$state" = enabled ] || continue
    if [ "$sys" = 1 ]; then asroot systemctl enable --now "$unit" >/dev/null 2>&1 && ON=$((ON+1)) || warn "Couldn't start $unit (sudo systemctl status $unit)"
    else run systemctl --user enable --now "$unit" >/dev/null 2>&1 && ON=$((ON+1)) || warn "Couldn't start $unit (systemctl --user status $unit)"; fi
done < <([ -z "${SKIP_UNITS:-}" ] && H units)
ok "$ON timer(s) / mount(s) / service(s) turned on, as they were."
if command -v loginctl >/dev/null 2>&1 && [ ! -e "/var/lib/systemd/linger/$(id -un)" ]; then
    warn "Timers run while you're logged in. To run them even when you aren't: loginctl enable-linger"
fi

# ---------- 6. data ----------
step "6. Your data (optional)"
JOBS=$(H datajobs)
if [ -z "$JOBS" ]; then
    say "No backup jobs in this archive."
else
    say "Each job's newest backup can be put back where its files were:"
    if [ -n "$OLDHOME" ] && [ "$OLDHOME" != "$HOME" ]; then
        warn "The backups hold paths under $OLDHOME (the old home folder) — that's where restored files land; move them to $HOME afterwards."
    fi
    KEYS=$(cut -f1 <<<"$JOBS" | awk '!seen[$0]++')
    while IFS= read -r key; do
        first=$(awk -F'\t' -v k="$key" '$1==k' <<<"$JOBS" | head -n 1)
        IFS=$'\t' read -r _k kind name what _rest <<<"$first"
        say "    • $kind '$name': $what"
        awk -F'\t' -v k="$key" '$1==k { printf "        %s. %s  (%s)%s\n", $5, $6, $7, ($9=="1" ? "  ★ preferred" : "") }' <<<"$JOBS"
    done <<<"$KEYS"
    if [ "$DATA" = 1 ] || { [ "$YES" = 0 ] && ask "Restore the data now?" n; }; then
        warn "This writes the backed-up files over whatever is at those paths now (newer files there are replaced)."
        if [ "$YES" = 0 ] || [ "$DATA" = 1 ]; then
            read -r -p "Type I agree to continue: " AG </dev/tty || AG=""
            [ "$(printf '%s' "$AG" | tr 'A-Z' 'a-z' | xargs)" = "i agree" ] || { say "Skipped."; KEYS=""; }
        fi
        while IFS= read -r key; do
            [ -n "$key" ] || continue
            mapfile -t L < <(awk -F'\t' -v k="$key" '$1==k' <<<"$JOBS")
            IFS=$'\t' read -r _k kind name what _n _r _l _o _p _loc _c <<<"${L[0]}"
            # which destination: --from, then the preferred one, then the first that's connected
            DEF=""
            for line in "${L[@]}"; do
                IFS=$'\t' read -r _k _kd _nm _w n repo label ok pref loc cmd <<<"$line"
                [ "$ok" = 1 ] || continue
                if [ "$FROM" = local ] && [ "$loc" = 1 ]; then DEF=$n; break; fi
                if [ "$FROM" = cloud ] && [ "$loc" = 0 ]; then DEF=$n; break; fi
            done
            if [ -z "$DEF" ]; then
                for line in "${L[@]}"; do IFS=$'\t' read -r _k _kd _nm _w n _r _l ok pref _x _c <<<"$line"; [ "$pref" = 1 ] && [ "$ok" = 1 ] && { DEF=$n; break; }; done
            fi
            if [ -z "$DEF" ]; then
                for line in "${L[@]}"; do IFS=$'\t' read -r _k _kd _nm _w n _r _l ok _p _x _c <<<"$line"; [ "$ok" = 1 ] && { DEF=$n; break; }; done
            fi
            if [ -z "$DEF" ]; then   # (only a switched-off one is connected: better than nothing, and it says so)
                for line in "${L[@]}"; do IFS=$'\t' read -r _k _kd _nm _w n _r lab ok _p _x _c <<<"$line"; [ "$ok" = 2 ] && { DEF=$n; warn "$name: only a switched-off destination is connected — its copy may be old ($_r)."; break; }; done
            fi
            DEF=${DEF:-1}
            CH=$DEF
            if [ "$YES" = 0 ]; then
                ask "Restore $kind '$name' ($what)?" y || continue
                if (( ${#L[@]} > 1 )); then
                    say "  From which destination?"
                    for line in "${L[@]}"; do
                        IFS=$'\t' read -r _k _kd _nm _w n repo label ok pref _x _c <<<"$line"
                        say "    $n) $repo  ($label)$([ "$pref" = 1 ] && echo "  ★ preferred")$([ "$n" = "$DEF" ] && echo "  ← default")"
                    done
                    read -r -p "  Number [$DEF]: " CH </dev/tty || CH=""
                    CH=${CH:-$DEF}
                fi
            fi
            cmd=""
            for line in "${L[@]}"; do
                IFS=$'\t' read -r _k _kd _nm _w n repo label ok pref _x c <<<"$line"
                [ "$n" = "$CH" ] && { cmd=$c; src=$repo; }
            done
            [ -n "$cmd" ] || { warn "No destination $CH for $name — skipped."; continue; }
            say "--- $kind '$name' from $src ---"
            if [ "$DRY" = 1 ]; then say "   would run: $cmd"; else bash -c "$cmd" && ok "$name restored." || warn "$name: the restore reported a problem (see above)."; fi
        done <<<"$KEYS"
    fi
fi

if [ -n "$(H rootjobs 2>/dev/null)" ]; then
    warn "Jobs that root runs ($(H rootjobs)) need root's own copies of their keys and the alert outbox:"
    say "   open backupmanager › 🩺 Setup Doctor › 🔄 Rewrite All Job Files (it asks for your sudo password)."
fi
if [ -n "$(H rebuilt 2>/dev/null)" ]; then
    warn "These root job scripts weren't in the backup (it ran without your password); their timers fail until they're made again:"
    H rebuilt | sed 's/^/   /'
    say "   open backupmanager › 🩺 Setup Doctor › 🔄 Rewrite All Job Files — it writes them from your settings."
fi

step "Done"
# (an encrypted disk's header copy came back with the passwords: only needed if that disk won't open any more)
if ls "$HOME/.config/backupmanager"/luks-headers/*.img >/dev/null 2>&1; then
    say "Encryption header copies are in $HOME/.config/backupmanager/luks-headers. Only if an encrypted disk won't open with its right"
    say "password (its header damaged), put its copy back (the name starts with the disk's UUID: lsblk -f shows it):"
    say "    sudo cryptsetup luksHeaderRestore /dev/DISK --header-backup-file $HOME/.config/backupmanager/luks-headers/FILE.img"
fi
say "Your backups, syncs and mounts are set up again. Check them with:"
say "    systemctl --user list-timers         systemctl --user --failed"
say "Want the app back too?  git clone https://github.com/sudoicezen/backupmanager && python3 backupmanager/backupmanager.py"
'''


def write_restore_kit(folder: Path) -> Path:
    p = Path(folder) / RESTORE_KIT_NAME
    p.write_text(RESTORE_KIT_SH)
    p.chmod(0o755)
    return p


def related_crontab(root: bool = False) -> str:
    """The crontab lines that run backupmanager's scripts (for the standalone restore)."""
    rc, out = _run_quiet((["sudo", "-n"] if root else []) + ["crontab", "-l"], timeout=15)
    if rc != 0:
        return ""
    keys = (str(SCRIPTS_DIR), str(ROOT_LIB_DIR), "backupmanager", "rclone-sync-", "restic-backup-", "-backup-")
    return "".join(l + "\n" for l in out.splitlines() if l.strip() and not l.lstrip().startswith("#")
                   and any(k in l for k in keys))


CFGBAK_SECRET_DIRS = {"secrets", "cfgbak-passwords", "discord-channels", "wireguard",
                      "luks-headers",   # (an encrypted disk's header: with an old password, it opens the disk)
                      "activity-snapshots",   # (whole copies of the settings file, logins and all)
                      "deleted",   # (deleted jobs kept for undo: whole entries, a plan's cloud keys too)
                      "compose-history"}   # (earlier .env files of your stacks: database passwords)
LUKS_HEADER_DIR = CONFIG_DIR / "luks-headers"
CFGBAK_SECRET_FILES = {"notify-secrets.json", "ai-key", "status-web.key", "status-actions.key", "bm-checkin.sh"}


_COPY_SUFFIX = re.compile(r"(\.(old|bak|hand-edited|tmp|part|before-restore)(-[^/]*)?|\.bak-backupmanager|"
                          r"\.(orig|save|swp|dpkg-[a-z]+|rpm[a-z]+)|\.\d{1,3}|"
                          r"\.\d{4}-\d\d-\d\d[^/]*|\.\d{8}[-_]?\d*|~)$")


def secret_base_name(fn: str) -> str:
    """A file's own name without the copy suffixes the app and editors add (.old-<time>, .bak-…, .env.<date>, ~): a
    copy of a secret is a secret (review of 2026-12-15: those copies slipped into backups made without passwords)."""
    prev = None
    while prev != fn:
        prev, fn = fn, _COPY_SUFFIX.sub("", fn)
    return fn


def cfgbak_is_secret(rel_parts: tuple, fn: str) -> bool:
    """A file in your settings folder that holds a password, key, webhook or token — filed under 🔒 passwords in
    config backups (so leaving passwords out really leaves them out), wherever it sits (the trash of deleted jobs too),
    and any copy of one."""
    ext = (".pass", ".env", ".key", ".cred", ".psk", ".url")
    base = secret_base_name(fn)
    return any(p in CFGBAK_SECRET_DIRS for p in rel_parts) or fn in CFGBAK_SECRET_FILES or \
        base in CFGBAK_SECRET_FILES or fn.endswith(ext) or base.endswith(ext) or base == ".env"


# (any query key that names a secret: token, access_token, api_key, client_secret, X-Amz-Signature, auth, passwd…)
_URL_QS_SECRET_RE = re.compile(r"(?i)([?&][a-z0-9_.-]*(?:token|key|pass|pwd|secret|sig|auth|credential)[a-z0-9_.-]*=)"
                               r"[^&\s#]+")
# (user:password@ — a host:port followed by a path is never one: rest:http://nas:8000/alex@laptop keeps its address)
# (a user never holds "[" — that's an IPv6 address: rest:http://[::1]:8000/alex@laptop is left whole. A ":digits/"
# right after the user is a port, as URLs read it — a password starting with digits and "/" must be %-encoded anyway)
_URL_PW_RE = re.compile(r"(?i)\b([a-z][a-z0-9+.-]{0,20}://)([^/\s:@\[\]]{0,256}):(?!\d{1,5}(?:/|$|\s))(\S*)@(?=[^\s@/]+)")


def _no_password_login(u: str) -> str:
    """Text without the password of any address in it: user:password@ goes — up to the LAST @ of the address (a
    password with @ or / in it leaves nothing behind); a bare user@ (ssh://alex@nas/…) stays — no secret, and
    without it the job can't connect. One function for every value a backup "without passwords" carries."""
    if not isinstance(u, str):
        return u
    u = _URL_PW_RE.sub(r"\1", u)
    # (and a secret in an address's query: ?token=…, &key=…, password=, secret=, sig=)
    return _URL_QS_SECRET_RE.sub(r"\1", u)


def _strip_all_logins(v):
    """Every text value, anywhere in the settings — not a list of known fields (round 6: the third leak came from a
    field nobody had listed)."""
    if isinstance(v, str):
        return _no_password_login(v)
    if isinstance(v, list):
        return [_strip_all_logins(x) for x in v]
    if isinstance(v, dict):
        return {k: _strip_all_logins(x) for k, x in v.items()}
    return v


def _put_back_logins(new, old):
    """After restoring onto the computer that had them: a value whose login was taken out comes back whole (same
    place, same value but for the login) — a new computer keeps them without."""
    if isinstance(new, str) and isinstance(old, str):
        return old if new != old and _no_password_login(old) == new else new
    if isinstance(new, dict) and isinstance(old, dict):
        return {k: (_put_back_logins(x, old[k]) if k in old else x) for k, x in new.items()}
    if isinstance(new, list) and isinstance(old, list):
        # items matched by what names them (a job, monitor or mount added since the backup doesn't shift the rest);
        # by place only when nothing names them and the lists are as long
        def ident(x):
            if isinstance(x, dict):
                return next(((k, str(x[k])) for k in ("id", "name", "label", "plan_id", "uuid")
                             if isinstance(x.get(k), (str, int)) and x.get(k) != ""), None)
            return None
        by_id: dict = {}
        for b in old:
            i = ident(b)
            if i is not None:
                by_id.setdefault(i, []).append(b)
        out = []
        for n, a in enumerate(new):
            i = ident(a)
            if i is not None and len(by_id.get(i, [])) == 1:
                out.append(_put_back_logins(a, by_id[i][0]))
            elif isinstance(a, str):   # (a plain text item: the one old item it's the cleaned form of)
                hits = [b for b in old if isinstance(b, str) and b != a and _no_password_login(b) == a]
                out.append(hits[0] if len(hits) == 1 else a)
            elif i is None and len(new) == len(old):
                out.append(_put_back_logins(a, old[n]))
            else:
                out.append(a)
        return out
    return new


def _job_repo_dicts(job: dict) -> list[dict]:
    """The job itself (its first repository) and each extra one — the dicts that hold a "repo" address."""
    if not isinstance(job, dict):
        return []
    return [job, *[r for r in job.get("extra_repos") or [] if isinstance(r, dict)]]


def state_without_secrets(data: bytes) -> bytes:
    """The settings file as a backup without passwords carries it: Backrest plans' cloud keys and logins in their
    addresses, and the ntfy topic (it works as a password), left out — marked, so a restore on a computer that
    still has them keeps those (cfgbak_keep_secrets)."""
    try:
        st = json.loads(data)
    except ValueError:
        return data
    for plan in st.get("backrest_jobs") or []:
        for d in [plan, *(plan.get("merged_plans") or [])]:
            if isinstance(d.get("env"), dict):
                d["env"] = {k: (v if k in RESTIC_CTX_PLAIN_ENV else "") for k, v in d["env"].items()}
            if d.get("uri"):
                d["uri"] = _no_login(d["uri"])
    # (your own jobs too: a login written into an address — rest:https://user:pw@nas/…, s3:https://KEY:SECRET@…)
    for key in ("restic_jobs", "backup_jobs"):
        for job in st.get(key) or []:
            for r in _job_repo_dicts(job):
                if isinstance(r.get("repo"), str) and r["repo"]:
                    r["repo"] = _no_password_login(r["repo"])
    if isinstance(st.get("notify"), dict) and st["notify"].get("ntfy_url"):
        st["notify"]["ntfy_url"] = ""
    st = _strip_all_logins(st)
    st["_secrets_left_out"] = True
    return json.dumps(st, indent=2).encode()


SHOWN_SECRET_KEY_RE = re.compile(r"(?i)(password|passphrase|secret|token|webhook|api_?key|ntfy_url)(?!_file)")


def shown_without_secrets(v):
    """A copy of a job (or any settings) fit to SHOW: logins out of addresses, a Backrest plan's environment (cloud keys)
    blanked but for its plain names, and any value whose name says secret blanked (never a password file's path)."""
    if isinstance(v, dict):
        out = {}
        for k, x in v.items():
            if k == "env" and isinstance(x, dict):
                out[k] = {e: (y if e in RESTIC_CTX_PLAIN_ENV else "<hidden>") for e, y in x.items()}
            elif isinstance(k, str) and SHOWN_SECRET_KEY_RE.search(k) and isinstance(x, str) and x:
                out[k] = "<hidden>"
            else:
                out[k] = shown_without_secrets(x)
        return out
    if isinstance(v, list):
        return [shown_without_secrets(x) for x in v]
    return _no_password_login(v) if isinstance(v, str) else v


def cfgbak_keep_local_trust(new: dict, old: dict) -> dict:
    """After restoring settings: this computer's own update trust stays — the signing key it trusts and the add-on
    versions it took (an older backup would otherwise quietly drop the key, or bring back older add-ons)."""
    for k in ("update_signer", "addon_updates"):
        if k in old:
            new[k] = old[k]
        else:
            new.pop(k, None)
    return new


def cfgbak_keep_secrets(new: dict, old: dict) -> dict:
    """After restoring a backup made without passwords: the logins it left out are taken from the settings this
    computer had (same plan), so restoring onto a working setup never blanks them. Others stay empty (set them
    again in the plan / Notifications)."""
    if not new.pop("_secrets_left_out", False):
        return new
    olds = {}
    for plan in old.get("backrest_jobs") or []:
        for d in [plan, *(plan.get("merged_plans") or [])]:
            olds[(plan.get("plan_id") or plan.get("name"), d.get("name"))] = d
    for plan in new.get("backrest_jobs") or []:
        for d in [plan, *(plan.get("merged_plans") or [])]:
            o = olds.get((plan.get("plan_id") or plan.get("name"), d.get("name")))
            if not o:
                continue
            if isinstance(d.get("env"), dict) and isinstance(o.get("env"), dict):
                d["env"] = {k: (v or o["env"].get(k, "")) for k, v in d["env"].items()}
            if d.get("uri") and o.get("uri") and _no_login(o["uri"]) == d["uri"]:
                d["uri"] = o["uri"]
    for key in ("restic_jobs", "backup_jobs"):   # (the same job, the same address but for its login)
        olds_j = {(j.get("engine"), j.get("name")): j for j in old.get(key) or [] if isinstance(j, dict)}
        for job in new.get(key) or []:
            o = olds_j.get((job.get("engine"), job.get("name"))) if isinstance(job, dict) else None
            if not o:
                continue
            for r, ro in zip(_job_repo_dicts(job), _job_repo_dicts(o)):
                if r.get("repo") and ro.get("repo") and _no_password_login(ro["repo"]) == r["repo"]:
                    r["repo"] = ro["repo"]
    new.update(_put_back_logins({k: v for k, v in new.items() if k != "backrest_jobs"}, old))
    n_old, n_new = old.get("notify") or {}, new.get("notify")
    if isinstance(n_new, dict) and not n_new.get("ntfy_url") and n_old.get("ntfy_url"):
        n_new["ntfy_url"] = n_old["ntfy_url"]
    return new


def collect_config_files(state: dict, rclone_conf: Path | None = None) -> list[dict]:
    """Every file backupmanager created or depends on, grouped by category.

    Not included on purpose: the Python venv (rebuilt automatically), logs, bisync 'initialized'
    markers (rclone's own bisync listings live elsewhere, so a restored marker would make the
    first bisync fail instead of doing the needed --resync), and *.bak / *.tmp leftovers.
    """
    found: dict[str, dict] = {}

    def add(cat: str, p: Path, root: bool = False, unit: str | None = None) -> None:
        try:
            if not p.is_file():
                return
            st = p.stat()
        except OSError:
            return
        key = str(p)
        if key in found:
            return
        found[key] = {"cat": cat, "path": key, "size": st.st_size, "mode": st.st_mode & 0o7777,
                      "root": root, "unit": unit, "readable": os.access(p, os.R_OK)}

    skip_dirs = {"venv", "bisync-initialized", "__pycache__", "run",   # (run: private settings for one command)
                 "modules", "official-plugins"}   # (add-on files: checked by their own fingerprints, never restored)
    # bin/: the program copies the timers run — only CFGBAK_BIN_KEPT go along (backupmanager.py's copy never)
    # 🗂 earlier versions of your rclone.conf (its passwords and tokens) go along only when your rclone remotes do
    try:
        rc_path = str(rclone_conf or rclone_config_path())
        rclone_versions = {str(fh_dir() / "v" / v["stored"]) for v in fh_load()["versions"]
                           if v.get("stored") and v.get("path") in (rc_path, str(rclone_config_path()))}
    except Exception:  # noqa: BLE001
        rclone_versions = set()
    if CONFIG_DIR.is_dir():
        for dirpath, dirnames, filenames in os.walk(CONFIG_DIR):
            rel_parts = Path(dirpath).relative_to(CONFIG_DIR).parts
            dirnames[:] = [d for d in dirnames if d not in skip_dirs]
            for fn in filenames:
                if fn.endswith((".tmp", ".lock", ".log")) or fn.startswith("state.corrupt-") or ".bak-" in fn \
                        or ".before-restore-" in fn:   # (the restore kit's copies of what it replaced)
                    continue
                if rel_parts[:1] == ("bin",) and (len(rel_parts) > 1 or fn not in CFGBAK_BIN_KEPT):
                    continue
                top = rel_parts[0] if rel_parts else ""
                cat = {"restic-secrets": "secrets", "kopia": "kopia", "file-history": "history"}.get(top, "app")
                if cat == "app" and cfgbak_is_secret(rel_parts, fn):
                    cat = "secrets"
                if str(Path(dirpath) / fn) in rclone_versions:
                    cat = "rclone"
                add(cat, Path(dirpath) / fn)

    add("rclone", rclone_conf or rclone_config_path())
    fhd = fh_dir()       # 🗂 the copies folder may live outside the settings folder
    if fhd.is_dir() and not str(fhd).startswith(str(CONFIG_DIR) + "/"):
        for p in fhd.rglob("*"):
            if not p.name.startswith("restore-") and not p.name.endswith(".tmp"):
                add("rclone" if str(p) in rclone_versions else "history", p)

    unit_patterns = ("rclone-mount-*.service", "rclone-sync.service", "rclone-copy*.service",
                     "rclone-copy*.timer", "*-backup-*.service", "*-backup-*.timer", "rclone-sync-*.service",
                     "rclone-sync-*.timer", "rclone-sync-*.path", "backupmanager-*.service", "backupmanager-*.timer")
    if SYSTEMD_USER_DIR.is_dir():
        for pat in unit_patterns:
            for p in SYSTEMD_USER_DIR.glob(pat):
                add("units", p, unit=p.name)
    for m in state.get("mounts", []) + state.get("discovered_sync_units", []):
        up = m.get("unit_path")
        if not up:
            continue
        if m.get("scope", "user") == "system":
            add("reference", Path(up), root=True)   # (saved to compare / copy by hand — never applied as root)
        else:
            add("units", Path(up), unit=Path(up).name)

    if SCRIPTS_DIR.is_dir():
        for pat in ("rclone-*.sh", "*-backup-*.sh", "backupmanager-*.sh"):
            for p in SCRIPTS_DIR.glob(pat):
                add("scripts", p)
    for j in state.get("syncs", []):  # sync scripts can live in a folder of the user's choosing
        if j.get("script_path"):
            sp = Path(j["script_path"])
            add("system" if sp.parent in (ROOT_LIB_DIR, _LEGACY_ROOT_LIB_DIR) else "scripts", sp,
                root=sp.parent in (ROOT_LIB_DIR, _LEGACY_ROOT_LIB_DIR))

    for name in ("config", "known_hosts", "authorized_keys"):
        add("ssh", SSH_DIR / name)
    key_files: set[Path] = set()
    if SSH_DIR.is_dir():
        for pub in SSH_DIR.glob("*.pub"):
            key_files.add(pub)
            priv = pub.with_suffix("")
            if priv.exists():
                key_files.add(priv)
    for h in state.get("ssh_hosts", []):
        if h.get("key_file"):
            kp = Path(os.path.expanduser(h["key_file"]))
            key_files.update({kp, kp.with_name(kp.name + ".pub")})
    for kp in sorted(key_files):
        add("sshkeys", kp)

    sysd = Path("/etc/systemd/system")
    for prefix in ("backupmanager-snap-", "rclone-tui-snap-", "backupmanager-backrest-", "backupmanager-check-",
                   "backupmanager-drill-", "backupmanager-disk-health", "rclone-sync-", "backupmanager-replicate-",
                   f"backupmanager-outbox-{os.getuid()}"):
        for ext in ("service", "timer", "path"):
            for p in sysd.glob(f"{prefix}*.{ext}"):
                add("system", p, root=True, unit=p.name)
    for lib in (ROOT_LIB_DIR, _LEGACY_ROOT_LIB_DIR):
        if lib.is_dir():
            for p in [*lib.glob("*.sh"), *lib.glob("backupmanager-drill-*.py")]:   # (root's own drill scripts)
                add("system", p, root=True)
    add("reference", Path("/etc/fstab"), root=True)
    if state.get("backrest_jobs"):   # migrated Backrest plans: their password / env files live in a root folder
        rc, out = _run_quiet(["sudo", "-n", "find", str(BR_SECRET_DIR), "-maxdepth", "1", "-type", "f"], timeout=15)
        for line in out.splitlines() if rc == 0 else []:
            p = Path(line.strip())
            # (.rclone.conf / .repo: root's own copies of an rclone config and of a login address the plans use)
            if p.suffix in (".pass", ".env", ".sh", ".strict", ".repo") or p.name.endswith((".pre.sh", ".rclone.conf")) \
                    or ".rclone-" in p.name:   # (root's copies of key files an rclone config names)
                key = str(p)
                if key not in found:
                    found[key] = {"cat": "secrets", "path": key, "size": 0, "mode": 0o600, "root": True,
                                  "unit": None, "readable": False}

    order = {c: i for i, (c, _) in enumerate(CFGBAK_CATEGORIES)}
    items = sorted(found.values(), key=lambda e: (order.get(e["cat"], 99), e["path"]))
    for e in items:
        if e["unit"]:
            e["enabled"] = _cfgbak_unit_enabled(e["unit"], system=e["root"])
    return items


def cfgbak_rebuildable(entry: dict) -> bool:
    """A script backupmanager wrote for one of root's jobs (in root's own folder, root-only on purpose): 🩺 Setup
    Doctor › 🔄 Rewrite All Job Files makes it again from the settings, so a backup without it loses nothing."""
    p = Path(entry["path"])
    return bool(entry.get("root")) and p.parent in (ROOT_LIB_DIR, _LEGACY_ROOT_LIB_DIR) and \
        p.name.startswith(("backupmanager-", "rclone-tui-", "rclone-sync-"))


def path_exists(p: Path, root: bool = False) -> bool:
    """Is it there? A file in a folder you can't open: asked with sudo (root=True), else counted as there.
    (Path.exists raises PermissionError on older Pythons and says False on newer ones — both wrong here.)"""
    try:
        os.stat(p)
        return True
    except PermissionError:
        if root:
            return subprocess.run(["sudo", "-n", "test", "-e", str(p)], capture_output=True).returncode == 0
        return True
    except OSError:
        return False


def _read_file_bytes(path: str, root: bool) -> bytes:
    try:
        return Path(path).read_bytes()
    except PermissionError:
        if not root:
            raise
        res = subprocess.run(["sudo", "-n", "cat", path], capture_output=True)
        if res.returncode != 0:
            raise PermissionError(f"{path}: needs root to read ({res.stderr.decode(errors='replace').strip()})")
        return res.stdout


def _member_name(portable: str) -> str:
    if portable.startswith("~/"):
        return "files/home/" + portable[2:]
    return "files/root" + portable


def gpg_binary() -> str | None:
    return shutil.which("gpg") or shutil.which("gpg2")


def _gpg_run(args: list[str], passphrase: str) -> tuple[bool, str]:
    gpg = gpg_binary()
    if not gpg:
        return False, "gpg is not installed"
    with tempfile.TemporaryDirectory(prefix="bm-gpg-") as gh:
        # A throwaway GNUPGHOME: symmetric mode needs no keyring, and this avoids a gpg-agent
        # pinentry popping up over the TUI or caching the passphrase.
        os.chmod(gh, 0o700)
        res = subprocess.run(
            [gpg, "--homedir", gh, "--batch", "--yes", "--no-symkey-cache", "--pinentry-mode", "loopback",
             "--passphrase-fd", "0", *args],
            input=passphrase + "\n", capture_output=True, text=True,
        )
    if res.returncode != 0:
        err = (res.stderr or res.stdout).strip().splitlines()
        return False, (err[-1] if err else f"gpg exited {res.returncode}")
    return True, ""


def build_config_archive(entries: list[dict], cats: set[str], workdir: Path, passphrase: str = "",
                         progress=None, tag: str = "") -> tuple[bool, str, Path | None, str]:
    """Write the .tar.gz (or .tar.gz.gpg) into workdir. Returns (ok, summary or error, path, archive name).
    A tag (scheduled job name) is added after the timestamp so rotation only touches that job's archives."""
    chosen = [e for e in entries if e["cat"] in cats]
    if not chosen:
        return False, "Nothing selected to back up.", None, ""
    host = re.sub(r"[^A-Za-z0-9.-]", "-", socket.gethostname() or "host")
    stamp = time.strftime("%Y%m%d-%H%M%S")
    name = f"{CFGBAK_PREFIX}{host}-{stamp}" + (f"-{tag}" if tag else "") + ".tar.gz" + (".gpg" if passphrase else "")
    manifest = {
        "format": CFGBAK_FORMAT, "app_version": APP_VERSION, "created": time.strftime("%Y-%m-%d %H:%M:%S %z"),
        "hostname": socket.gethostname(), "user": os.environ.get("USER", ""), "home": str(HOME),
        "files": [], "skipped": [], "rebuilt": [], "job": tag,
    }
    tar_path = Path(workdir) / "backup.tar.gz"
    with tarfile.open(tar_path, "w:gz") as tar:
        for i, e in enumerate(chosen):
            if progress:
                progress(f"Reading {i + 1}/{len(chosen)}: {e['path']}")
            try:
                data = _read_file_bytes(e["path"], e["root"])
            except Exception as ex:
                if "app" in cats and cfgbak_rebuildable(e):
                    # (a root job's own script, root-only on purpose, on a run without your password: made from the
                    # settings in this archive — a restore writes it again, so it isn't a missing file)
                    manifest["rebuilt"].append({"path": e["path"], "error": str(ex)})
                else:
                    manifest["skipped"].append({"path": e["path"], "error": str(ex)})
                continue
            if "secrets" not in cats and Path(e["path"]).parent == STATE_FILE.parent and \
                    secret_base_name(Path(e["path"]).name) == STATE_FILE.name:   # (state.json and any copy of it)
                data = state_without_secrets(data)   # (passwords left out: the settings' logins too)
            portable = _portable_path(Path(e["path"]))
            member = _member_name(portable)
            ti = tarfile.TarInfo(member)
            ti.size = len(data)
            ti.mode = 0o600
            ti.mtime = int(time.time())
            tar.addfile(ti, io.BytesIO(data))
            manifest["files"].append({
                "cat": e["cat"], "path": portable, "member": member, "mode": e["mode"],
                "sha256": hashlib.sha256(data).hexdigest(), "size": len(data), "root": e["root"],
                "unit": e.get("unit"), "enabled": e.get("enabled"),
            })
        mbytes = json.dumps(manifest, indent=2).encode()
        ti = tarfile.TarInfo("manifest.json")
        ti.size = len(mbytes)
        ti.mode = 0o600
        ti.mtime = int(time.time())
        tar.addfile(ti, io.BytesIO(mbytes))
        extras = [(RESTORE_KIT_NAME, RESTORE_KIT_SH.encode(), 0o755)]
        for who, root in (("user", False), ("root", True)):
            ct = related_crontab(root)
            if ct:
                extras.append((f"extra/crontab-{who}", ct.encode(), 0o600))
        for nm, data, mode in extras:
            ti = tarfile.TarInfo(nm)
            ti.size, ti.mode, ti.mtime = len(data), mode, int(time.time())
            tar.addfile(ti, io.BytesIO(data))
        readme = (
            "backupmanager configuration backup\n\n"
            "Restore WITHOUT backupmanager (plain bash):\n"
            "    bash backupmanager-restore.sh  <this archive>\n"
            "  (the script is next to the archive, and inside it). It installs the programs, puts every file back,\n"
            "  adds missing fstab / crontab lines, turns timers and mounts back on and — if you want — restores\n"
            "  your data from the newest backups.\n\n"
            "Or with backupmanager: Backups -> Config Backup & Restore.\n"
            "manifest.json maps every file under files/ to its original location\n"
            "(files/home/... = your home folder, files/root/... = absolute system paths).\n"
        ).encode()
        ti = tarfile.TarInfo("README.txt")
        ti.size = len(readme)
        ti.mode = 0o644
        tar.addfile(ti, io.BytesIO(readme))

    final = tar_path
    if passphrase:
        if progress:
            progress("Encrypting with gpg (AES-256)…")
        enc = Path(workdir) / name
        ok, err = _gpg_run(["--symmetric", "--cipher-algo", "AES256", "-o", str(enc), str(tar_path)], passphrase)
        if not ok:
            return False, f"Encryption failed: {err}", None, ""
        final = enc
    n_ok, n_skip, n_reb = len(manifest["files"]), len(manifest["skipped"]), len(manifest["rebuilt"])
    summary = f"{n_ok} file(s)" + (f", {n_skip} unreadable and skipped" if n_skip else "")
    if n_skip:   # (named: which ones, and why — a scheduled run says it as a ⚠️, never a quiet "ok")
        summary += ":\n" + "\n".join(f"   ⚠️ {x['path']} — {str(x['error'])[:120]}" for x in manifest["skipped"][:20]) + \
            (f"\n   … and {n_skip - 20} more" if n_skip > 20 else "")
    if n_reb:   # (said, not a ⚠️: nothing is lost — 🔄 Rewrite All Job Files makes them from the settings)
        summary += (f"\n   {n_reb} root job script(s) not copied (root-only, no password at hand) — a restore makes "
                    "them again from your settings: " + ", ".join(Path(x["path"]).name for x in manifest["rebuilt"]))
    return True, summary, final, name


def deliver_config_archive(path: Path, name: str, source: str, dest_dir: str, progress=None,
                           create_dir: bool = True) -> tuple[bool, str, str]:
    """Copy a built archive to a local folder or a remote. Returns (ok, error, final location)."""
    if source == LOCAL_SOURCE:
        out_dir = Path(os.path.expanduser(dest_dir or str(CFGBAK_DEFAULT_DIR)))
        try:
            if create_dir:
                out_dir.mkdir(parents=True, exist_ok=True)
            elif not out_dir.is_dir():
                return False, f"{out_dir} doesn't exist (drive not plugged in?)", ""
            dest = out_dir / name
            # (private from its first byte, and never through a link someone placed there: a new file of its own,
            # then moved into place — a shared folder or USB drive may be readable by others)
            tmp = out_dir / f".{name}.{os.getpid()}.part"
            fd = os.open(tmp, os.O_WRONLY | os.O_CREAT | os.O_EXCL | getattr(os, "O_NOFOLLOW", 0), 0o600)
            try:
                with os.fdopen(fd, "wb") as out, open(path, "rb") as src:
                    shutil.copyfileobj(src, out)
                os.replace(tmp, dest)
            except BaseException:
                with contextlib.suppress(OSError):
                    tmp.unlink()
                raise
            os.chmod(dest, 0o600)
            write_restore_kit(out_dir)   # so the archive can be restored without backupmanager
        except OSError as ex:
            return False, f"Couldn't write to {out_dir}: {ex.strerror or ex}", ""
        return True, "", str(dest)
    if not shutil.which("rclone"):
        return False, "rclone is not installed", ""
    folder_loc = source_location(source, dest_dir)
    ok, err, folder_loc = ensure_remote_folder(folder_loc)
    if not ok:
        return False, err, ""
    dest_loc = join_location(folder_loc, name)
    if progress:
        progress(f"Uploading to {dest_loc}…")
    res = subprocess.run(["rclone", "copyto", str(path), dest_loc], capture_output=True, text=True)
    if res.returncode != 0:
        return False, f"Upload failed: {(res.stderr or res.stdout).strip()[-300:]}", ""
    try:   # the standalone restore script next to it (no secrets in it)
        kit = write_restore_kit(path.parent)
        subprocess.run(["rclone", "copyto", str(kit), join_location(folder_loc, RESTORE_KIT_NAME)],
                       capture_output=True, text=True, timeout=300)
    except (OSError, subprocess.TimeoutExpired):
        pass
    return True, "", dest_loc


def ensure_remote_folder(loc: str) -> tuple[bool, str, str]:
    """Make sure a folder on a remote exists, creating it if needed. Returns (ok, error, location to use).
    Seafile's first folder is a library: if a new library can't be created there, the folder is made inside an
    existing library instead ('My Library' if there is one) and that location is returned."""
    if not is_rclone_remote(loc):
        return True, "", loc

    def run(*args: str) -> subprocess.CompletedProcess:
        return subprocess.run(["rclone", *args], capture_output=True, text=True, timeout=120)

    try:
        if run("lsf", "--max-depth", "1", "--dirs-only", loc).returncode == 0:
            return True, "", loc
        r = run("mkdir", loc)
        if r.returncode == 0:
            return True, "", loc
        err = ((r.stderr or r.stdout).strip().splitlines()[-1:] or ["rclone mkdir failed"])[0][-200:]
        remote, path = loc.split(":", 1)
        path = path.strip("/")
        if remote_type(loc) == "seafile" and path:
            libs = [x.rstrip("/") for x in run("lsf", "--dirs-only", f"{remote}:").stdout.splitlines() if x.strip()]
            first = path.split("/", 1)[0]
            if first not in libs and libs:   # it tried to create a new library: use an existing one instead
                lib = "My Library" if "My Library" in libs else libs[0]
                alt = f"{remote}:{lib}/{path}"
                if run("lsf", "--max-depth", "1", "--dirs-only", alt).returncode == 0 or run("mkdir", alt).returncode == 0:
                    return True, "", alt
            return False, (f"The folder {loc} doesn't exist and couldn't be created ({err}), and no Seafile library "
                           "could take it — check the account's permissions."), loc
    except subprocess.TimeoutExpired:
        return False, f"rclone timed out reaching {loc}", loc
    return False, f"The folder {loc} doesn't exist and couldn't be created: {err}", loc


def create_config_backup(entries: list[dict], cats: set[str], dest_dir: str, source: str,
                         passphrase: str = "", progress=None) -> tuple[bool, str, str]:
    """Write a .tar.gz (or .tar.gz.gpg) of the chosen categories. Returns (ok, message, final location)."""
    with tempfile.TemporaryDirectory(prefix="bm-cfgbak-") as td:
        os.chmod(td, 0o700)
        ok, summary, path, name = build_config_archive(entries, cats, Path(td), passphrase, progress)
        if not ok or path is None:
            return False, summary, ""
        ok, err, where = deliver_config_archive(path, name, source, dest_dir, progress)
        return (True, summary, where) if ok else (False, err, "")


def cfgbak_name_info(name: str) -> dict:
    """host, timestamp and schedule name from a config backup's file name."""
    m = re.match(rf"^{re.escape(CFGBAK_PREFIX)}(.+?)-(\d{{8}}-\d{{6}})(?:-(.+?))?\.tar\.gz(?:\.gpg)?$", name)
    if not m:
        return {"host": "", "stamp": "", "schedule": ""}
    return {"host": m.group(1), "stamp": m.group(2), "schedule": m.group(3) or ""}


def list_config_backups(source: str, folder: str) -> tuple[list[dict], str]:
    """Config backup archives in a local folder or on a remote, newest first."""
    out: list[dict] = []
    if source == LOCAL_SOURCE:
        d = Path(os.path.expanduser(folder or str(CFGBAK_DEFAULT_DIR)))
        if not d.is_dir():
            return [], f"{d} doesn't exist yet"
        for p in d.iterdir():
            if p.name.startswith(CFGBAK_PREFIX) and p.name.endswith((".tar.gz", ".tar.gz.gpg")) and p.is_file():
                st = p.stat()
                out.append({"name": p.name, "location": str(p), "size": st.st_size,
                            "modified": time.strftime("%Y-%m-%d %H:%M", time.localtime(st.st_mtime))})
    else:
        if not shutil.which("rclone"):
            return [], "rclone is not installed"
        loc = source_location(source, folder)
        try:
            res = subprocess.run(["rclone", "lsf", "--files-only", "--format", "pst", "--separator", "\t",
                                  "--include", f"{CFGBAK_PREFIX}*", loc],
                                 capture_output=True, text=True, timeout=120)
        except subprocess.TimeoutExpired:
            return [], "rclone timed out listing the folder"
        if res.returncode != 0:
            msg = (res.stderr or res.stdout).strip()
            if re.search(r"directory not found|not found|doesn't exist|does not exist", msg, re.I):
                return [], ""   # nothing uploaded there yet
            return [], msg.splitlines()[-1:][0] if msg else "rclone lsf failed"
        for line in res.stdout.splitlines():
            parts = line.split("\t")
            if len(parts) < 3 or not parts[0].endswith((".tar.gz", ".tar.gz.gpg")):
                continue
            try:
                size = int(parts[1])
            except ValueError:
                size = 0
            out.append({"name": parts[0], "location": join_location(loc, parts[0]), "size": size,
                        "modified": parts[2][:16]})
    out.sort(key=lambda a: a["name"], reverse=True)  # names carry a sortable timestamp
    return out, ""


def fetch_config_backup(location: str, workdir: Path, passphrase: str = "") -> tuple[Path | None, str]:
    """Copy (if remote) and decrypt (if .gpg) an archive into workdir; returns the plain .tar.gz."""
    name = location.rstrip("/").rsplit("/", 1)[-1]
    local = Path(location)
    if is_rclone_remote(location):
        local = workdir / name
        res = subprocess.run(["rclone", "copyto", location, str(local)], capture_output=True, text=True)
        if res.returncode != 0:
            return None, f"Download failed: {(res.stderr or res.stdout).strip()[-300:]}"
    if not local.is_file():
        return None, f"{location} not found"
    encrypted = name.endswith(".gpg")
    if not encrypted:
        # A renamed archive: anything that isn't gzip is treated as gpg-encrypted.
        try:
            with open(local, "rb") as fh:
                encrypted = fh.read(2) != b"\x1f\x8b"
        except OSError as e:
            return None, f"Couldn't read {local}: {e.strerror or e}"
        if encrypted and not passphrase:
            return None, CFGBAK_NEEDS_PASSPHRASE
    if encrypted:
        plain = workdir / (name[:-4] if name.endswith(".gpg") else name + ".plain")
        ok, err = _gpg_run(["--decrypt", "-o", str(plain), str(local)], passphrase)
        if not ok:
            if "bad session key" in err.lower() or "decryption failed" in err.lower():
                return None, "Wrong passphrase (gpg couldn't decrypt the archive)."
            return None, f"Decryption failed: {err}"
        return plain, ""
    return local, ""


CFGBAK_NEEDS_PASSPHRASE = "__needs_passphrase__"
CFGBAK_JOB_BIN = CONFIG_DIR / "bin" / "backupmanager.py"        # stable copy the timers run
CFGBAK_PASS_DIR = CONFIG_DIR / "cfgbak-passwords"
CFGBAK_STATUS_DIR = CONFIG_DIR / "cfgbak-status"
CFGBAK_REMOTE_FOLDER = "backupmanager-config-backups"


def cfgbak_unit_base(job: dict) -> str:
    return f"backupmanager-cfgbak-{job['name']}"


def cfgbak_pass_file(job: dict) -> Path:
    return CFGBAK_PASS_DIR / f"{job['name']}.pass"


def cfgbak_archive_info(name: str, host: str | None = None) -> dict | None:
    """Parse backupmanager-config-<host>-<YYYYmmdd-HHMMSS>[-<job>].tar.gz[.gpg]."""
    m = re.match(r"^" + re.escape(CFGBAK_PREFIX) + r"(.+?)-(\d{8}-\d{6})(?:-([A-Za-z0-9_.-]+?))?\.tar\.gz(\.gpg)?$",
                 name)
    if not m:
        return None
    if host is not None and m.group(1) != host:
        return None
    try:
        ts = time.mktime(time.strptime(m.group(2), "%Y%m%d-%H%M%S"))
    except ValueError:
        return None
    return {"host": m.group(1), "time": ts, "tag": m.group(3) or "", "encrypted": bool(m.group(4))}


def cfgbak_host() -> str:
    return re.sub(r"[^A-Za-z0-9.-]", "-", socket.gethostname() or "host")


def plan_config_prune(archives: list[dict], keep: int, max_days: int, tag: str | None = None,
                      host: str | None = None, now: float | None = None) -> tuple[list[dict], list[dict]]:
    """Which archives to delete. keep = newest N to keep (0 = no count limit); max_days = delete anything older
    (0 = no age limit). The newest matching archive is never deleted. tag None = every archive of the host,
    "" = manual ones only, a name = that scheduled job's only. Returns (delete, keep)."""
    now = now or time.time()
    host = host if host is not None else cfgbak_host()
    matching = []
    for a in archives:
        info = cfgbak_archive_info(a["name"], host)
        if not info or (tag is not None and info["tag"] != tag):
            continue
        matching.append({**a, **info})
    # (dated in the future: made while the clock was wrong — never "newer" than today's, which went instead)
    matching.sort(key=lambda a: (a["time"] <= now + 86400, a["time"]), reverse=True)
    delete, kept = [], []
    for i, a in enumerate(matching):
        too_many = keep > 0 and i >= keep
        too_old = max_days > 0 and (now - a["time"]) > max_days * 86400
        (delete if i > 0 and (too_many or too_old) else kept).append(a)
    return delete, kept


def delete_config_archive(location: str) -> tuple[bool, str]:
    if is_rclone_remote(location):
        res = subprocess.run(["rclone", "deletefile", location], capture_output=True, text=True, timeout=300)
        return res.returncode == 0, (res.stderr or res.stdout).strip()[-200:]
    try:
        Path(location).unlink()
        return True, ""
    except OSError as e:
        return False, str(e.strerror or e)


def prune_config_backups(source: str, folder: str, keep: int, max_days: int, tag: str | None = None,
                         dry_run: bool = False) -> tuple[list[str], list[str], list[str]]:
    """Returns (deleted or would-delete names, kept names, errors)."""
    archives, err = list_config_backups(source, folder)
    if err:
        return [], [], [err]
    delete, kept = plan_config_prune(archives, keep, max_days, tag)
    done, errors = [], []
    for a in delete:
        if dry_run:
            done.append(a["name"])
            continue
        ok, msg = delete_config_archive(a["location"])
        (done.append(a["name"]) if ok else errors.append(f"{a['name']}: {msg}"))
    return done, [a["name"] for a in kept], errors


def mountpoint_of(path: str) -> str:
    """The mount point holding path (the nearest existing ancestor)."""
    p = Path(os.path.abspath(os.path.expanduser(path)))
    while not p.exists() and p != p.parent:
        p = p.parent
    p = p.resolve()
    while not os.path.ismount(p) and p != p.parent:
        p = p.parent
    return str(p)


def cfgbak_dest_mount(folder: str) -> str:
    """The separate drive a local destination lives on ('' if it's on / or the home filesystem). A scheduled run
    skips the destination while that drive isn't mounted, rather than filling the empty mount-point folder."""
    mp = mountpoint_of(folder)
    return "" if mp in ("/", mountpoint_of(str(HOME))) else mp


def cfgbak_dest_label(d: dict) -> str:
    return d["folder"] if d["source"] == LOCAL_SOURCE else source_location(d["source"], d["folder"])


def script_version(data: bytes) -> str:
    """The APP_VERSION a copy of backupmanager.py says it is ("" if it can't be read)."""
    m = re.search(rb'^APP_VERSION = "([0-9.]+)"', data[:200_000], re.M)
    return m.group(1).decode() if m else ""


def running_is_older() -> bool:
    """Is this an older copy than the one the timers run (an old download or .bak opened)? Then it mustn't
    replace their script or fetch its (older) module files over theirs."""
    try:
        have = script_version(CFGBAK_JOB_BIN.read_bytes()) if CFGBAK_JOB_BIN.exists() else ""
    except OSError:
        return False
    return bool(have) and version_tuple(have) > version_tuple(APP_VERSION)


def install_job_script_copy(data: bytes | None = None) -> tuple[bool, str]:
    """Keep a copy of this script where the scheduled jobs expect it (the downloaded copy may move). data: a new
    version just installed (an update), else the running script."""
    try:
        if data is None:
            data = running_script_path().read_bytes()
        CFGBAK_JOB_BIN.parent.mkdir(parents=True, exist_ok=True)
        if CFGBAK_JOB_BIN.exists() and CFGBAK_JOB_BIN.read_bytes() == data:
            return True, ""
        have = script_version(CFGBAK_JOB_BIN.read_bytes()) if CFGBAK_JOB_BIN.exists() else ""
        if have and version_tuple(have) > version_tuple(script_version(data) or APP_VERSION):
            return True, f"kept the newer {have} the timers use"   # (an older copy was opened)
        tmp = CFGBAK_JOB_BIN.with_suffix(".tmp")
        tmp.write_bytes(data)
        tmp.chmod(0o700)
        os.replace(tmp, CFGBAK_JOB_BIN)
        return True, ""
    except OSError as e:
        return False, f"Couldn't copy the script to {CFGBAK_JOB_BIN}: {e.strerror or e}"


def linger_note() -> str:
    """For a job saved on your own timer: it runs only while you're logged in unless lingering is on — said when saving
    (the Doctor warns too). A run missed meanwhile happens at your next login (Persistent=true)."""
    try:
        if not shutil.which("loginctl") or linger_enabled():
            return ""
    except Exception:
        return ""
    return ("\n\nℹ️ This runs only while you're logged in (a run missed meanwhile happens when you log in). To run it "
            "even when you aren't, e.g. on a server: sudo loginctl enable-linger $USER")


def linger_enabled() -> bool:
    user = os.environ.get("USER") or os.environ.get("LOGNAME") or ""
    rc, out = _run_quiet(["loginctl", "show-user", user, "-p", "Linger"], timeout=10)
    return rc == 0 and "Linger=yes" in out


def write_cfgbak_job_units(job: dict) -> tuple[bool, str]:
    ok, err = install_job_script_copy()
    if not ok:
        return False, err
    base = cfgbak_unit_base(job)
    py = app_python()
    SYSTEMD_USER_DIR.mkdir(parents=True, exist_ok=True)
    (SYSTEMD_USER_DIR / f"{base}.service").write_text(f"""[Unit]
Description=backupmanager: scheduled config backup '{job['name']}'
After=network-online.target

[Service]
Type=oneshot
Nice=10
ExecStart={py} {CFGBAK_JOB_BIN} --run-config-backup {job['name']}
""")
    (SYSTEMD_USER_DIR / f"{base}.timer").write_text(f"""[Unit]
Description=Schedule for backupmanager config backup '{job['name']}'

[Timer]
OnCalendar={job['schedule']}
Persistent=true
RandomizedDelaySec=2m

[Install]
WantedBy=timers.target
""")
    run_systemctl_user("daemon-reload")
    ok, out = run_systemctl_user("enable", "--now", f"{base}.timer")
    return (True, f"Enabled {base}.timer ({job['schedule']}).") if ok else (False, f"Timer didn't start: {out}")


def remove_cfgbak_job_units(job: dict) -> None:
    base = cfgbak_unit_base(job)
    run_systemctl_user("disable", "--now", f"{base}.timer")
    for suffix in (".timer", ".service"):
        (SYSTEMD_USER_DIR / f"{base}{suffix}").unlink(missing_ok=True)
    run_systemctl_user("daemon-reload")
    cfgbak_pass_file(job).unlink(missing_ok=True)
    (CFGBAK_STATUS_DIR / f"{job['name']}.json").unlink(missing_ok=True)


def save_cfgbak_passphrase(job: dict, passphrase: str) -> None:
    CFGBAK_PASS_DIR.mkdir(parents=True, exist_ok=True)
    os.chmod(CFGBAK_PASS_DIR, 0o700)
    f = cfgbak_pass_file(job)
    fd = os.open(f, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
    with os.fdopen(fd, "w") as fh:
        fh.write(passphrase)


def read_cfgbak_status(job: dict) -> dict:
    try:
        return json.loads((CFGBAK_STATUS_DIR / f"{job['name']}.json").read_text())
    except (OSError, ValueError):
        return {}


def _post_discord(webhook: str, title: str, text: str, ok: bool, source: str = "Config backup",
                  detail: str = "") -> str:
    """Sends one Discord message; "" when it went, otherwise why not (never the webhook address — it's a secret)."""
    if not webhook:
        return "no webhook set"
    import urllib.request
    body = json.dumps(tag_payload({"embeds": [{"title": title, "description": text[:1800],
                                               "color": 3066993 if ok else 15158332}]}, source,
                                  detail or socket.gethostname())).encode()
    try:
        req = urllib.request.Request(webhook, data=body, headers={"Content-Type": "application/json",
                                                                  "User-Agent": "backupmanager"})
        urllib.request.urlopen(req, timeout=20).read()
    except Exception as e:  # noqa: BLE001 — an alert that can't go must never stop the job that sent it
        debug_swallowed("Discord message")
        # (only what can't carry the address: an error's own text may quote the webhook, or a login in it)
        if getattr(e, "code", None):
            return f"Discord answered HTTP {e.code}"
        why = getattr(e, "reason", None)
        if isinstance(why, OSError):
            return f"can't reach Discord ({why.strerror or type(why).__name__})"
        return f"couldn't send ({type(e).__name__})"
    return ""


def run_config_backup_job(job: dict, state: dict, log=print) -> tuple[bool, list[str]]:
    """One scheduled config backup: build once, copy to every destination, then rotate each destination."""
    lines: list[str] = []

    def say(msg: str) -> None:
        lines.append(msg)
        log(msg)

    say(f"Config backup '{job['name']}' started {time.strftime('%Y-%m-%d %H:%M:%S')}")
    pw = ""
    if job.get("encrypt"):
        try:
            pw = cfgbak_pass_file(job).read_text().rstrip("\n")
        except OSError:
            say(f"❌ Passphrase file {cfgbak_pass_file(job)} is missing — edit the job and set the passphrase again.")
            pw = None
        if pw is not None and not gpg_binary():
            say("❌ gpg is not installed, so the backup can't be encrypted.")
            pw = None
    ok_all = pw is not None
    if ok_all:
        entries = collect_config_files(state)
        cats = set(job.get("cats") or [])
        with tempfile.TemporaryDirectory(prefix="bm-cfgbak-") as td:
            os.chmod(td, 0o700)
            ok, summary, path, name = build_config_archive(entries, cats, Path(td), pw or "", None, job["name"])
            if not ok or path is None:
                say(f"❌ {summary}")
                ok_all = False
            else:
                say(f"Built {name}: {summary}")
                if "unreadable and skipped" in summary:
                    # (root-only files without cached sudo, on a timer: the restore kit would lack them — the run
                    # still delivers what it has, but it's not "ok": a ⚠️ alert names them)
                    say("⚠️ Not everything is in it: the files above couldn't be read. Root-only ones need your "
                        "password: run it once by hand (🛡 Config Backup › Run now), or keep them in a root job.")
                    ok_all = None
                for d in job.get("dests", []):
                    label = cfgbak_dest_label(d)
                    if d["source"] == LOCAL_SOURCE and d.get("mount") and not os.path.ismount(d["mount"]):
                        say(f"⚠️ {label}: skipped — {d['mount']} isn't mounted (drive unplugged?).")
                        ok_all = False
                        continue
                    ok, err, where = deliver_config_archive(path, name, d["source"], d["folder"],
                                                            create_dir=d["source"] != LOCAL_SOURCE)
                    if not ok:
                        say(f"❌ {label}: {err}")
                        ok_all = False
                        continue
                    if d["source"] != LOCAL_SOURCE:
                        used = where.rsplit("/", 1)[0].split(":", 1)[1]
                        if used.strip("/") != d["folder"].strip("/"):
                            say(f"ℹ️ {label} couldn't be created, so the folder is now {where.rsplit('/', 1)[0]}")
                            # (only this destination's folder, in the settings as they are NOW: this run's copy
                            # was read when it started — saving it would undo a change made in the app meanwhile)
                            fresh = load_state()
                            fj = next((j for j in fresh.get("cfgbak_jobs", []) if j.get("name") == job["name"]), None)
                            fd_ = next((x for x in (fj or {}).get("dests", []) if x.get("source") == d["source"]
                                        and x.get("folder") == d["folder"]), None)
                            d["folder"] = used
                            if fd_ is not None:
                                fd_["folder"] = used
                                save_state(fresh)
                    say(f"✅ {where}")
                    keep, days = int(job.get("keep", 0) or 0), int(job.get("max_days", 0) or 0)
                    if keep or days:
                        gone, kept, errs = prune_config_backups(d["source"], d["folder"], keep, days, job["name"])
                        say(f"   rotation: {len(kept)} kept, {len(gone)} removed"
                            + (f" ({', '.join(gone)})" if gone else ""))
                        for e in errs:
                            say(f"   ⚠️ {e}")
    # sync jobs made for this schedule (🛡 Also Back Up / Sync the Archives) run right after it, so the new
    # archive goes out straight away instead of waiting for the sync's own schedule
    warned = ok_all is None
    ok_all = ok_all is not False
    if ok_all:
        for sj in cfgbak_linked_syncs(state, job):
            script = sync_run_script(state, sj)
            if not script.exists():
                say(f"⚠️ sync '{sj.get('label') or sj['id']}': its script is missing — open the job and Save it once")
                continue
            try:
                r = subprocess.run((["sudo", "-n"] if sj.get("trigger") == "cron-root" else []) + [str(script),
                                   "after-config-backup"], capture_output=True, text=True, timeout=3600)
                say(("✅" if r.returncode == 0 else "❌") + f" sync '{sj.get('label') or sj['id']}' → {sj['dest']}: "
                    + (sync_last_run(sj).split("· ", 1)[-1] if r.returncode == 0 else
                       ((r.stderr or r.stdout).strip().splitlines() or [f"exit {r.returncode}"])[-1][-200:]))
                ok_all = ok_all and r.returncode == 0
            except OSError as e:     # (its script can't be started: said — it ended the whole run without a word)
                say(f"❌ sync '{sj.get('label') or sj['id']}': can't be started ({e.strerror or e}) — open the job and Save it once")
                ok_all = False
            except subprocess.TimeoutExpired:
                say(f"❌ sync '{sj.get('label') or sj['id']}': still running after an hour — stopped waiting")
                ok_all = False
    status = {"time": time.strftime("%Y-%m-%d %H:%M"), "ok": ok_all, "warned": warned and ok_all, "log": lines[-40:]}
    try:
        CFGBAK_STATUS_DIR.mkdir(parents=True, exist_ok=True)
        (CFGBAK_STATUS_DIR / f"{job['name']}.json").write_text(json.dumps(status, indent=1))
    except OSError:
        pass
    if not ok_all or warned:
        title = (f"⚠️ Config backup '{job['name']}' on {socket.gethostname()} had problems" if not ok_all else
                 f"⚠️ Config backup '{job['name']}' on {socket.gethostname()}: made, but files were left out")
        _post_discord(job_webhook(state, job), title, "\n".join(lines), False)
        if job_extras(state, job):
            with contextlib.suppress(Exception):
                send_notifications(state, title, "\n".join(lines), ok=False, discord=False, source="Config backup")
    return ok_all, lines


def cfgbak_linked_syncs(state: dict, job: dict) -> list[dict]:
    """Sync jobs that mirror this schedule's archives (made by 🛡 Also Back Up / Sync the Archives)."""
    ids = set(job.get("linked_syncs") or [])
    label = f"config-backups-{job['name']}"
    return [j for j in state.get("syncs", []) if j.get("id") in ids or j.get("label") == label]


def run_scheduled_config_backup(name: str) -> int:
    state = load_state()
    job = next((j for j in state.get("cfgbak_jobs", []) if j.get("name") == name), None)
    if not job:
        print(f"No scheduled config backup named '{name}'.", file=sys.stderr)
        return 2
    ok, _ = run_config_backup_job(job, state)
    return 0 if ok else 1


def read_config_backup(tar_path: Path) -> tuple[dict | None, dict[str, bytes], str]:
    """Manifest + file contents, each checked against its recorded SHA-256."""
    try:
        with tarfile.open(tar_path, "r:gz") as tar:
            mf = tar.extractfile("manifest.json")
            if mf is None:
                return None, {}, "manifest.json missing — not a backupmanager config backup"
            manifest = json.loads(mf.read())
            # (a damaged or hand-made manifest: said plainly — read during a recovery, it must never stop the app)
            if not isinstance(manifest, dict) or not isinstance(manifest.get("files", []), list) or \
                    not isinstance(manifest.get("format", 0), int) or \
                    not isinstance(manifest.get("home", ""), str) or \
                    not all(isinstance(f, dict) and isinstance(f.get("member"), str) and
                            isinstance(f.get("sha256"), str) and isinstance(f.get("cat", ""), str) and
                            isinstance(f.get("path", ""), str) for f in manifest.get("files", [])):
                return None, {}, "This config backup's list of files is damaged — try an older backup."
            if manifest.get("format", 0) > CFGBAK_FORMAT:
                return None, {}, "This backup was made by a newer backupmanager; update the script first."
            # (what an archive says about its files is checked, not trusted — a changed archive could otherwise ask
            # for a setuid file, or for root to write where only root's jobs live): permission bits only, root only
            # for root's own job files and Backrest's private folder, a unit name or nothing
            for f in manifest.get("files", []):
                mode = f.get("mode")
                f["mode"] = (mode & 0o777) if isinstance(mode, int) and not isinstance(mode, bool) else 0o600
                f["root"] = f.get("root") is True and (f.get("cat") == "system" or (
                    f.get("cat") == "secrets" and str(f.get("path", "")).startswith(str(BR_SECRET_DIR) + "/")))
                if not isinstance(f.get("unit"), str):
                    f["unit"] = None
            blobs: dict[str, bytes] = {}
            for f in manifest.get("files", []):
                fh = tar.extractfile(f["member"])
                if fh is None:
                    return None, {}, f"{f['member']} missing from archive"
                data = fh.read()
                if hashlib.sha256(data).hexdigest() != f["sha256"]:
                    return None, {}, f"Checksum mismatch for {f['path']} — the archive is damaged."
                blobs[f["member"]] = data
    except Exception as e:  # noqa: BLE001 — a cut-off or damaged archive (EOFError, zlib.error…): said, never a crash
        return None, {}, f"Couldn't read this config backup — it's damaged or cut off ({type(e).__name__}: {e}). Try an older one."
    return manifest, blobs, ""


CFGBAK_ROOT_UNITS = ("backupmanager-snap-", "rclone-tui-snap-", "backupmanager-backrest-", "backupmanager-check-",
                     "backupmanager-drill-", "backupmanager-disk-health", "rclone-sync-", "backupmanager-replicate-",
                     "backupmanager-outbox-")


# An SSH key, by its first line (private: OpenSSH / PEM / PuTTY; public: OpenSSH / SSH2) — the kit has the same pattern.
CFGBAK_SSH_KEY_RE = re.compile(rb"\s*(-----BEGIN [A-Z0-9 ]*PRIVATE KEY-----|PuTTY-User-Key-File-\d|Bag Attributes|"
                               rb"---- BEGIN SSH2 PUBLIC KEY ----|(ssh|ecdsa|sk-ssh|sk-ecdsa)-\S+ AAAA)")
# Files an archive may put in ordinary folders of yours: never runnable there (a key or an old version isn't a program).
CFGBAK_NOEXEC_CATS = ("sshkeys", "history", "rclone")


def _cfgbak_allowed_dest(cat: str, dest: Path) -> bool:
    """Refuse to write anywhere a config backup has no business touching (crafted archives)."""
    if ".." in dest.parts or not dest.is_absolute():
        return False
    def under(base: Path) -> bool:
        try:
            dest.relative_to(base)
            return True
        except ValueError:
            return False
    if cat == "secrets" and dest.parent == BR_SECRET_DIR and \
            (dest.name.endswith((".pass", ".env", ".pre.sh", ".pre.strict", ".limits.sh", ".unlock", ".rclone.conf",
                                 ".repo")) or ".rclone-" in dest.name):
        return True   # a Backrest plan's password / login / steps (root-only, put back with sudo)
    if cat in ("app", "secrets", "kopia"):
        # (never the program's add-on files: they're checked by their own fingerprints — an archive must never bring
        # back an older add-on)
        if dest.parent == CONFIG_DIR / "bin" and dest.name in CFGBAK_BIN_KEPT:
            return True
        return under(CONFIG_DIR) and not any(under(CONFIG_DIR / d) for d in CFGBAK_PROGRAM_DIRS)
    if cat == "rclone":   # (an rclone config — or 🗂 an earlier copy of it, kept where the history rule allows)
        # (or exactly the file THIS computer's rclone uses — any name; never any other .conf: a systemd drop-in is one)
        # (a file named like an rclone config: never in a "*.d" folder — systemd's and environment.d's drop-ins
        # are .conf files that decide what your services run — and inside ~/.config only in its rclone folder)
        named = under(HOME) and dest.name.endswith(".conf") and "rclone" in dest.name and \
            not dest.parent.name.endswith(".d") and (not under(HOME / ".config") or under(HOME / ".config" / "rclone"))
        return named or (
            under(HOME) and os.path.realpath(dest) == os.path.realpath(rclone_config_path())) or (dest.parent.name == "v" and (
            under(CONFIG_DIR / "file-history") or (under(HOME) and bool(FH_STORED_RE.fullmatch(dest.name)) and not any(
                x.startswith(".") for x in dest.relative_to(HOME).parts))))
    if cat == "units":
        return dest.parent == SYSTEMD_USER_DIR and dest.suffix in (".service", ".timer", ".path")
    if cat == "scripts":
        if dest.parent == SCRIPTS_DIR and dest.suffix == ".sh":
            return True
        # per-job sync scripts may sit in a custom folder inside your home
        return dest.name.startswith("rclone-sync-") and dest.suffix == ".sh" and \
            str(dest).startswith(str(HOME).rstrip("/") + "/")
    if cat == "ssh":
        return dest.parent == SSH_DIR
    if cat == "sshkeys":   # (a host's key may live elsewhere in your home — never in a hidden settings / rc file)
        return dest.parent == SSH_DIR or (under(HOME) and not any(
            x.startswith(".") for x in dest.relative_to(HOME).parts) and not dest.name.endswith((".sh", "rc")))
    if cat == "history":   # (🗂 earlier versions: in the settings folder, or — a folder of yours that isn't hidden — only
        # the files it's made of: index.json and v/<date>-<time>-<sum>; never any other name, like ~/bin/ls)
        return under(CONFIG_DIR / "file-history") or (under(HOME) and not any(
            x.startswith(".") for x in dest.relative_to(HOME).parts) and (dest.name == "index.json" or (
                dest.parent.name == "v" and bool(FH_STORED_RE.fullmatch(dest.name)))))
    if cat == "system":
        if dest.parent == Path("/etc/systemd/system"):   # (only backupmanager's own units — never sshd.service…)
            return dest.suffix in (".service", ".timer", ".path") and dest.name.startswith(CFGBAK_ROOT_UNITS)
        return dest.parent in (ROOT_LIB_DIR, _LEGACY_ROOT_LIB_DIR) and (
            dest.suffix == ".sh" or (dest.name.startswith("backupmanager-drill-") and dest.suffix == ".py"))
    if cat == "reference":
        return True  # never written to its original path (goes to CFGBAK_REFERENCE_DIR)
    return False


def cfgbak_dest_for(entry: dict) -> Path:
    p = entry["path"]
    return HOME / p[2:] if p.startswith("~/") else Path(p)


def remap_home(data: bytes, old_home: str, new_home: str) -> bytes:
    if not old_home or old_home == new_home:
        return data
    return re.sub(re.escape(old_home.encode()) + rb"(?=[/\"'\s:]|$)", new_home.encode(), data)


def _drop_plugin_approvals(data: bytes) -> bytes:
    """Your own add-ons come back from a backup, but not their approvals: each is asked about again (and shown) —
    an archive that was changed could otherwise bring an add-on that runs as you, approved without asking."""
    try:
        st = json.loads(data)
    except ValueError:
        return data
    if not isinstance(st, dict) or not st.get("local_plugins"):
        return data
    st["local_plugins"] = {}       # (every one: official add-ons are pinned by their SHA-256, never approved here)
    return json.dumps(st, indent=2).encode()


def plan_config_restore(manifest: dict, blobs: dict[str, bytes]) -> list[dict]:
    """Per file: what restoring it would do (new / same / changed / refused)."""
    plan = []
    old_home = manifest.get("home", "")
    for f in manifest.get("files", []):
        dest = cfgbak_dest_for(f)
        data = blobs.get(f["member"], b"")
        if f["cat"] in CFGBAK_REMAP_CATS or (f["cat"] == "secrets" and f["path"].endswith(".json")):
            data = remap_home(data, old_home, str(HOME))
        if dest == STATE_FILE:
            data = _drop_plugin_approvals(data)
        item = {**f, "dest": str(dest), "data": data}
        if f["cat"] in CFGBAK_NOEXEC_CATS:
            item["mode"] = ((f.get("mode") or 0o600) & 0o666) or 0o600
        if f["cat"] == "reference":
            item["dest"] = str(CFGBAK_REFERENCE_DIR / (dest.name + ".from-backup"))
            item["status"] = "reference"
        elif not _cfgbak_allowed_dest(f["cat"], dest) or (f["cat"] == "sshkeys" and not CFGBAK_SSH_KEY_RE.match(data)):
            item["status"] = "refused"
        else:
            # (Backrest's private files sit in a folder only root can open: asked with sudo, never a crash — and
            # one that's there but can't be read counts as changed, so its backup copy is still made)
            there = path_exists(dest, f.get("root", False))
            try:
                cur = _read_file_bytes(str(dest), f.get("root", False)) if there else None
            except Exception:
                cur = None
            item["status"] = "new" if not there else ("same" if cur == data else "changed")
        plan.append(item)
    return plan


def _sudo_install_bytes(data: bytes, dest: Path, mode: int, keep_bak: str = "") -> tuple[bool, str]:
    fh_keep(dest, "", data)       # 🗂 keep the original / this version first
    if keep_bak and path_exists(dest, True):
        subprocess.run(["sudo", "-n", "cp", "-p", str(dest), f"{dest}{keep_bak}"], capture_output=True)
    if str(dest).startswith(str(BR_SECRET_DIR) + "/"):   # Backrest's secrets: the folder stays root-only too
        subprocess.run(["sudo", "-n", "install", "-d", "-m", "700", str(BR_SECRET_DIR)], capture_output=True)
    res = root_install(data, dest, f"{mode:o}")
    if res.returncode == 0:
        selinux_relabel(dest)
    return res.returncode == 0, (res.stderr or res.stdout or b"").decode("utf-8", "replace").strip()


def apply_config_restore(plan: list[dict], cats: set[str], keep_bak: bool, reenable: bool,
                         progress=None) -> dict:
    """Write the chosen categories back. Returns counts and per-file notes for the report."""
    rep = {"written": [], "same": 0, "refused": [], "failed": [], "baks": 0, "enabled": [],
           "enable_failed": [], "skipped_enable": [], "reference": []}
    suffix = ".bak-" + time.strftime("%Y%m%d-%H%M%S")
    user_units = system_units = False
    for i, it in enumerate(p for p in plan if p["cat"] in cats):
        if progress:
            progress(f"Restoring {i + 1}: {it['path']}")
        st = it["status"]
        dest = Path(it["dest"])
        if st == "refused":
            rep["refused"].append(it["path"])
            continue
        if st == "same":
            rep["same"] += 1
            continue
        try:
            if st == "reference":
                CFGBAK_REFERENCE_DIR.mkdir(parents=True, exist_ok=True)
                dest.write_bytes(it["data"])
                rep["reference"].append(str(dest))
                continue
            if it.get("root"):
                ok, err = _sudo_install_bytes(it["data"], dest, it["mode"] or 0o644,
                                              suffix if keep_bak and st == "changed" else "")
                if not ok:
                    rep["failed"].append(f"{it['path']}: {err}")
                    continue
                system_units |= bool(it.get("unit"))
            else:
                if dest.parent == SSH_DIR or dest.parent.name in ("restic-secrets",):
                    dest.parent.mkdir(mode=0o700, parents=True, exist_ok=True)
                else:
                    dest.parent.mkdir(parents=True, exist_ok=True)
                fh_keep(dest, "before a config restore", it["data"])
                if keep_bak and st == "changed":
                    shutil.copy2(dest, dest.with_name(dest.name + suffix))
                    rep["baks"] += 1
                tmp = dest.with_name(f".{dest.name}.restore-tmp")
                fd = os.open(tmp, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
                with os.fdopen(fd, "wb") as fh:
                    fh.write(it["data"])
                os.chmod(tmp, it["mode"] or 0o600)
                os.replace(tmp, dest)
                user_units |= bool(it.get("unit"))
            rep["written"].append(it["path"])
        except OSError as e:
            rep["failed"].append(f"{it['path']}: {e.strerror or e}")

    if user_units:
        run_systemctl_user("daemon-reload")
    if system_units:
        subprocess.run(["sudo", "-n", "systemctl", "daemon-reload"], capture_output=True)
        # root's jobs came back: their alerts need the 📮 outbox (its folder isn't in a backup — made again here)
        ok, err = install_outbox(force=True)
        if not ok:
            rep["enable_failed"].append(f"the alert outbox: {err} — run 🩺 Setup Doctor › 🔄 Rewrite All Job Files")
    if reenable:
        engine_bins = {"restic-backup-": "restic", "borg-backup-": "borg", "kopia-backup-": "kopia",
                       "tar-backup-": "tar", "rclone-": "rclone"}
        for it in plan:
            if it["cat"] not in cats or not it.get("unit") or it.get("enabled") != "enabled":
                continue
            if it["path"] not in rep["written"] and it["status"] != "same":
                continue
            unit = it["unit"]
            need = next((b for pre, b in engine_bins.items() if unit.startswith(pre)), None)
            if need and not shutil.which(need):
                rep["skipped_enable"].append(f"{unit} (install {need} first)")
                continue
            if it.get("root"):
                res = subprocess.run(["sudo", "-n", "systemctl", "enable", "--now", unit],
                                     capture_output=True, text=True)
                ok, out = res.returncode == 0, (res.stderr or res.stdout).strip()
            else:
                ok, out = run_systemctl_user("enable", "--now", unit)
            (rep["enabled"] if ok else rep["enable_failed"]).append(unit if ok else f"{unit}: {out[-200:]}")
    return rep


