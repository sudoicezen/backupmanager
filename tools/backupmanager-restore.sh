#!/usr/bin/env bash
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
