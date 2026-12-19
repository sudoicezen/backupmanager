"""backupmanager module: vmlab — the recovery rehearsal (a throw-away VM)

BUILT by tools/build.py from the src/ pieces listed under "@module vmlab" in src/PARTS: edit those,
not this file. It runs inside backupmanager.py's own namespace, after its SHA-256 matched the one
that version of backupmanager.py expects; its page methods are added to BackupManagerApp."""
MODULE_KIND = "namespace"


# --- 💽 Cloud images and libvirt access for the recovery rehearsal's throw-away VMs (the practice lab that also used
# them was retired in 2026.12.10.242) ---
LAB_IMAGES = {
    "ubuntu": ("Ubuntu 24.04 LTS (has ZFS and Btrfs)", "https://cloud-images.ubuntu.com/noble/current/"
               "noble-server-cloudimg-amd64.img", "ubuntu24.04"),
    "debian": ("Debian 12 (Btrfs; ZFS needs the contrib repository)", "https://cloud.debian.org/images/cloud/"
               "bookworm/latest/debian-12-generic-amd64.qcow2", "debian12"),
}


def lab_cmd(cmd: list[str]) -> list[str]:
    """You were just added to the 'libvirt' group, but this login doesn't have it yet: run with it (sg)."""
    try:
        import grp
        gid = grp.getgrnam("libvirt").gr_gid
        member = getpass_user() in grp.getgrnam("libvirt").gr_mem
    except (KeyError, ImportError):
        return cmd
    if member and gid not in os.getgroups() and os.geteuid() != 0 and shutil.which("sg"):
        return ["sg", "libvirt", "-c", shlex.join(cmd)]
    return cmd
# --- 💽 where VMs' disks live (practice lab, recovery rehearsal): a folder, a ZFS pool (zvols) or Btrfs ---
VM_STORE_FUNCS = r"""SUDO=${SUDO:-sudo}
store_prep() {   # the place for the VMs' disks: a ZFS dataset (zvols), a Btrfs subvolume (no copy-on-write) or a folder
    case "$STORE_KIND" in
        zvol)  $SUDO zfs list -H -o name "$STORE" >/dev/null 2>&1 || $SUDO zfs create -p -o canmount=off "$STORE" || return 1 ;;
        btrfs) if ! $SUDO test -d "$STORE"; then
                   $SUDO btrfs subvolume create "$STORE" >/dev/null || return 1
                   $SUDO chattr +C "$STORE"     # no copy-on-write for VM disks (they'd fragment badly)
               fi ;;
        *)     $SUDO mkdir -p "$STORE" || return 1 ;;
    esac
    $SUDO mkdir -p "$IMGDIR"
}
disk_path() { if [ "$STORE_KIND" = zvol ]; then echo "/dev/zvol/$STORE/$1"; else echo "$STORE/$1.${2:-qcow2}"; fi; }
disk_opts() {   # virt-install --disk options for a disk made here
    if [ "$STORE_KIND" = zvol ] || [ "${1:-}" = raw ]; then echo "driver.type=raw,cache=none,io=native,discard=unmap"
    else echo "driver.type=qcow2,discard=unmap"; fi
}
mk_zvol() {   # NAME SIZE_GB — thin (-s), 16K blocks, lz4, hidden from this computer's disk scans (volmode=dev),
              # only metadata cached on the host (the VM caches its own data)
    $SUDO zfs create -s -V "$2G" -o volblocksize=16K -o compression=lz4 -o volmode=dev -o primarycache=metadata \
        "$STORE/$1" || return 1
    for _ in $(seq 1 30); do [ -e "/dev/zvol/$STORE/$1" ] && return 0; $SUDO udevadm settle 2>/dev/null; sleep 1; done
    echo "the zvol $STORE/$1 didn't appear"; return 1
}
disk_root() {   # NAME SIZE_GB BASE-IMAGE → a VM's system disk, made from the cloud image
    if [ "$STORE_KIND" = zvol ]; then
        mk_zvol "$1" "$2" || return 1
        local tz=(); qemu-img convert --help 2>&1 | grep -q target-is-zero && tz=(--target-is-zero)
        $SUDO qemu-img convert -n "${tz[@]}" -O raw "$3" "$(disk_path "$1")"
    else
        $SUDO qemu-img create -q -f qcow2 -F qcow2 -b "$3" "$(disk_path "$1")" "$2G"
    fi
}
disk_data() {   # NAME SIZE_GB [raw] → a blank disk (raw: a plain file this computer can mount too)
    if [ "$STORE_KIND" = zvol ]; then mk_zvol "$1" "$2"
    elif [ "${3:-}" = raw ]; then $SUDO truncate -s "$2G" "$(disk_path "$1" img)"
    else $SUDO qemu-img create -q -f qcow2 "$(disk_path "$1")" "$2G"; fi
}
disk_rm() {
    if [ "$STORE_KIND" = zvol ]; then $SUDO zfs destroy -r "$STORE/$1" 2>/dev/null
    else $SUDO rm -f "$STORE/$1.qcow2" "$STORE/$1.img"; fi
    return 0
}
store_destroy() {   # every disk in the place, the place itself and the downloaded image
    case "$STORE_KIND" in
        zvol)  $SUDO zfs destroy -r "$STORE" 2>/dev/null ;;
        btrfs) $SUDO find "$STORE" -mindepth 1 -delete 2>/dev/null; $SUDO btrfs subvolume delete "$STORE" >/dev/null 2>&1 ;;
        *)     $SUDO rm -rf "$STORE" ;;
    esac
    $SUDO rm -rf "$IMGDIR"
}
"""


def vm_store_sh(kind: str, where: str) -> str:
    q = shlex.quote
    imgdir = f"/var/lib/libvirt/images/{os.path.basename(where.rstrip('/')) or 'vm'}-base" if kind == "zvol" else where
    return f"STORE_KIND={kind}; STORE={q(where)}; IMGDIR={q(imgdir)}\n" + VM_STORE_FUNCS


def _free_at(path: str) -> int | None:
    p = path
    while p and not os.path.exists(p):
        p = os.path.dirname(p.rstrip("/")) or "/"
    try:
        st = os.statvfs(p or "/")
        return st.f_bavail * st.f_frsize
    except OSError:
        return None


def vm_storage_options(name: str) -> list[dict]:
    """Where VMs' disks can go: ZFS pools (a zvol per disk), Btrfs file systems (a subvolume), libvirt's folder."""
    out = []
    if shutil.which("zfs"):
        rc, txt = _run_quiet(["zfs", "list", "-H", "-p", "-o", "name,avail", "-d", "0"], timeout=20)
        for line in txt.splitlines() if rc == 0 else []:
            p = line.split("\t")
            if len(p) == 2 and p[1].isdecimal():
                out.append({"kind": "zvol", "where": f"{p[0]}/{name}", "free": int(p[1]),
                            "label": f"🧊 ZFS pool {p[0]}: a zvol per disk, tuned for VMs — {human_size(int(p[1]))} "
                                     f"free (removing = zfs destroy {p[0]}/{name})"})
    seen = set()
    for src, mp, typ in _proc_mounts():
        if typ != "btrfs" or src in seen or mp.startswith(("/boot", "/snap", "/var/lib/docker", "/run")) or "/." in mp:
            continue
        seen.add(src)
        free = _free_at(mp)
        out.append({"kind": "btrfs", "where": mp.rstrip("/") + f"/{name}-vms", "free": free,
                    "label": f"🌳 Btrfs {mp}: a subvolume of its own, copy-on-write off for the disks — "
                             f"{human_size(free or 0)} free"})
    d = f"/var/lib/libvirt/images/{name}"
    out.append({"kind": "dir", "where": d, "free": _free_at(d),
                "label": f"📁 libvirt's usual folder ({d}) — {human_size(_free_at(d) or 0)} free"})
    out.append({"kind": "dir", "where": "", "free": None, "label": "📁 Another folder (type it below)"})
    return out


def vm_store_problem(kind: str, where: str) -> str | None:
    """Why VMs can't keep their disks there (libvirt runs them as its own user)."""
    if kind == "zvol":
        return None if re.match(r"^[A-Za-z0-9][\w.:-]*(/[\w.:-]+)+$", where) else "That isn't a ZFS dataset name."
    if not where.startswith("/"):
        return "Use a full path."
    p = os.path.dirname(where.rstrip("/"))
    while p and p != "/":
        if os.path.exists(p):
            try:
                if not os.stat(p).st_mode & 0o001:
                    return (f"libvirt runs the VMs as its own user, which can't get into {p} (only its owner can). "
                            f"Pick a folder outside it — or let others pass through it: chmod o+x {p}")
            except OSError:
                pass
        p = os.path.dirname(p)
    return None


def vm_store_fields(cur_kind: str, cur_where: str, name: str, ask: bool = True) -> tuple[list[dict], list[dict]]:
    """The 'where do the VMs' disks go' question. ask=True: nothing is chosen until the person picks (a ZFS pool,
    Btrfs or a folder) — it never quietly reuses the last place."""
    opts = vm_storage_options(name)
    pick = None if ask else next((str(i) for i, o in enumerate(opts)
                                  if o["kind"] == cur_kind and o["where"] == cur_where), None)
    if pick is None and cur_where and not ask:
        pick = str(len(opts) - 1)
    choices = [(o["label"], str(i)) for i, o in enumerate(opts)]
    if pick is None:
        pick = ""
        choices = [("👉 Choose where the VMs' disks go…", "")] + choices
    return opts, [
        {"kind": "select", "id": "store", "label": "Where the VMs' disks go:", "value": pick, "options": choices},
        {"kind": "input", "id": "store_dir", "label": "   Another folder:",
         "value": cur_where if pick == str(len(opts) - 1) else "", "placeholder": "/srv/vms"}]


def vm_store_choice(opts: list[dict], v: dict) -> tuple[str, str, int | None]:
    if not str(v.get("store", "")).strip():
        return "", "", None                 # not chosen yet
    o = opts[int(v.get("store", "0"))]
    if not o["where"]:
        w = os.path.expanduser(v.get("store_dir", "").strip()).rstrip("/")
        return "dir", w, _free_at(w)
    return o["kind"], o["where"], o["free"]
# =========================================================================================
# --- 🚑 DISASTER-RECOVERY REHEARSAL: a throw-away VM rebuilt from your backups, cut off from your network ---
# =========================================================================================
DR_DIR_DEFAULT = HOME / "backupmanager-rehearsal"
DR_NET_ISO, DR_NET_BUILD = "192.168.124", "192.168.125"
DR_MAC = "52:54:00:b4:7c:0a"
DR_IMAGE_URL = LAB_IMAGES["ubuntu"][1]
DR_COMPOSE_NAMES = ("docker-compose.yml", "docker-compose.yaml", "compose.yml", "compose.yaml")
DR_INSIDE_PY = r'''#!/usr/bin/env python3
"""backupmanager — disaster-recovery rehearsal: the part that runs INSIDE the throw-away VM (as root).
Plain Python 3, nothing to install. Reads /dr/plan.json and /dr/shares.json.
  place   put the restored files where they were (system folders are kept aside in /dr/from-backup)
  images  list the container images the stacks need
  prepare (from scratch) cut off the network, mount the shared folders, write the restore guide, add dr-restore
  restore (from scratch) YOU restore: asks for each repository's password and restores through the read-only gateway
  run     cut off the network, mount the shared folders, switch restored jobs off, start the stacks, load the
          databases, check everything — and write /dr/report.json"""
import getpass
import glob
import json
import os
import re
import shlex
import subprocess
import sys
import tempfile
import time
import urllib.error
import urllib.request

DR = "/dr"
HOST_IP = "192.168.124.1"
SAFE_TOP = ("/home", "/srv", "/opt", "/mnt", "/media", "/data", "/root", "/var/www", "/storage", "/docker", "/appdata",
            "/tank", "/pool", "/volume1")
TOOL_RE = re.compile(r"(rclone|syncthing|duplicati|restic|borgmatic|/borg|kopia|resilio|rsync|backrest|urbackup|"
                     r"duplicacy|rsnapshot|watchtower|diun|ouroboros)", re.I)
DB_RE = re.compile(r"(^|/)(postgres|postgis|pgvecto|mysql|mariadb|mongo)", re.I)
SEARCH_PATH_FIX = ("s/SELECT pg_catalog.set_config('search_path', '', false);/"
                   "SELECT pg_catalog.set_config('search_path', 'public, pg_catalog', true);/g")


def load(name, default):
    try:
        with open(os.path.join(DR, name)) as fh:
            return json.load(fh)
    except (OSError, ValueError):
        return default


PLAN = load("plan.json", {})
SHARES = load("shares.json", [])
REPORT = {"stacks": [], "notes": [], "disabled": [], "shares": [], "isolation": {}, "started": time.time()}


def log(msg):
    print(time.strftime("%H:%M:%S"), msg, file=sys.stderr, flush=True)


def run(cmd, timeout=900, inp=None):
    """(rc, stdout, stderr)"""
    try:
        r = subprocess.run(cmd, shell=isinstance(cmd, str), capture_output=True, timeout=timeout, input=inp,
                           executable="/bin/bash" if isinstance(cmd, str) else None)
        return r.returncode, r.stdout.decode("utf-8", "replace"), r.stderr.decode("utf-8", "replace")
    except subprocess.TimeoutExpired:
        return 124, "", "timed out"
    except OSError as e:
        return 127, "", str(e)


def q(s):
    return shlex.quote(str(s))


def is_safe(p):
    return any(p == t or p.startswith(t + "/") for t in SAFE_TOP)


def literal(p):
    """A real name for restic's --include, which reads a pattern: [ ] * ? and \\ match themselves."""
    return re.sub(r"([\[\]*?\\])", r"\\\1", p)


def literal_line(p):
    """The same as a line of an --include-file: restic trims each line and reads $NAME in it ($$ is a plain $)."""
    p = literal(p).replace("$", "$$").replace("\n", "?")
    return p[:-1] + "[" + p[-1] + "]" if p[-1:].isspace() else p


# ---------------------------------------------------------------- place
def move_in(src, dst, top=True):
    """Put a restored file or folder at its place: moved, not copied (a copy needed the disk space twice), joined with
    a folder that's there already. Returns what went wrong ([] = all of it is there)."""
    isdir = os.path.isdir(src) and not os.path.islink(src)
    try:
        if isdir and os.path.isdir(dst) and (top or not os.path.islink(dst)):
            bad = []
            for c in sorted(os.listdir(src)):
                bad += move_in(os.path.join(src, c), os.path.join(dst, c), False)
            if not bad:
                s = os.stat(src)
                os.chown(dst, s.st_uid, s.st_gid)
                os.chmod(dst, s.st_mode & 0o7777)
                os.utime(dst, ns=(s.st_atime_ns, s.st_mtime_ns))
                os.rmdir(src)
            return bad
        if not (isdir and os.path.lexists(dst)):
            os.rename(src, dst)
            return []
    except OSError:
        pass      # (another file system, or something else in the way: rsync does it, and says why it can't)
    if not isdir and os.path.isdir(dst) and not os.path.islink(dst):
        return [f"{dst}: there is a folder of that name"]
    rc, _o, err = run(["rsync", "-a", "--numeric-ids", "--remove-source-files", src + ("/" if isdir else ""),
                       dst + ("/" if isdir else "")], timeout=86400)
    return [f"{dst}: {err.strip()[-160:] or 'rsync ended with code ' + str(rc)}"] if rc else []


def cmd_place():
    src = DR + "/restore"
    placed, aside, failed = [], [], []

    why = []

    def note_failed(p, bad):
        for b in bad:
            log(f"couldn't place {b}")
        if bad:
            why.append(f"couldn't put {p} in place: {bad[0]}" + (f" (and {len(bad) - 1} more)" if len(bad) > 1 else ""))

    def place(rel):
        p = "/" + rel
        full = os.path.join(src, rel)
        isdir = os.path.isdir(full) and not os.path.islink(full)
        if is_safe(p):
            os.makedirs(os.path.dirname(p) or "/", exist_ok=True)
            bad = move_in(full, p)
            (failed if bad else placed).append(p)
            note_failed(p, bad)
            return
        if isdir and any(t.startswith(p + "/") for t in SAFE_TOP):
            for c in sorted(os.listdir(full)):
                place(rel + "/" + c)
            return
        dest = DR + "/from-backup" + p
        os.makedirs(os.path.dirname(dest), exist_ok=True)
        bad = move_in(full, dest)
        (failed if bad else aside).append(p)
        note_failed(p, bad)

    if os.path.isdir(src):
        for c in sorted(os.listdir(src)):
            place(c)
    with open(DR + "/placed.json", "w") as fh:
        json.dump({"placed": placed, "aside": aside, "failed": failed, "why": why}, fh)      # ("why" goes in the report)
    log(f"placed {len(placed)} folder(s); kept {len(aside)} system folder(s) aside in {DR}/from-backup" +
        (f"; {len(failed)} could NOT be put in place" if failed else ""))
    return 0


def place_full():
    """Full restore: the restored files are on a data disk of their own — put them in place with bind mounts (no
    copy): folders this VM doesn't have yet are mounted whole, existing ones are looked into."""
    dev = "/dev/disk/by-id/virtio-bmdrdata"
    for _ in range(30):
        if os.path.exists(dev):
            break
        time.sleep(1)
    os.makedirs(DR + "/full", exist_ok=True)
    rc, _o, err = run(["mount", "-o", "noatime", dev, DR + "/full"])
    if rc:
        REPORT["notes"].append("the data disk with the full restore couldn't be mounted: " + err.strip()[-200:])
        return False
    src = DR + "/full/tree"
    binds = []

    def place(rel):
        p = "/" + rel
        full = os.path.join(src, rel)
        isdir = os.path.isdir(full) and not os.path.islink(full)
        if is_safe(p) or not (isdir and any(t.startswith(p + "/") for t in SAFE_TOP)):
            dest = p if is_safe(p) else DR + "/from-backup" + p
            if isdir and os.path.isdir(dest) and os.listdir(dest):
                for c in sorted(os.listdir(full)):
                    place(rel + "/" + c)
                return
            if os.path.islink(full):
                os.makedirs(os.path.dirname(dest), exist_ok=True)
                rc2, _o2, err2 = run(["cp", "-a", full, dest])
                if rc2:
                    REPORT["notes"].append(f"couldn't put {p} in place: {err2.strip()[-160:]}")
                return
            if isdir:
                os.makedirs(dest, exist_ok=True)
            else:
                os.makedirs(os.path.dirname(dest), exist_ok=True)
                if not os.path.exists(dest):
                    open(dest, "a").close()
            rc2, _o2, err2 = run(["mount", "--bind", full, dest])
            if rc2 == 0:
                binds.append(dest)
            else:
                log(f"couldn't put {p} in place: {err2.strip()[-160:]}")
                REPORT["notes"].append(f"couldn't put {p} in place: {err2.strip()[-160:]}")
            return
        for c in sorted(os.listdir(full)):
            place(rel + "/" + c)

    if os.path.isdir(src):
        for c in sorted(os.listdir(src)):
            place(c)
    _rc, used, _e = run(["df", "-B1", "--output=used", DR + "/full"])
    REPORT["full"] = {"mounted": len(binds), "bytes": int((used.split() or ["0", "0"])[-1] or 0)}
    log(f"full restore in place: {len(binds)} folder(s) / file(s) mounted from the data disk")
    return True


# ---------------------------------------------------------------- compose helpers
ROOT = os.environ.get("DR_ROOT", "").rstrip("/")     # images: the compose files are under /dr/hint for now


def compose_cmd(st):
    return ["docker", "compose", "--project-directory", ROOT + st["dir"], "-f", ROOT + st["file"]]


def stack_config(st):
    rc, out, err = run(compose_cmd(st) + ["config", "--format", "json"], timeout=180)
    if rc != 0:
        return None, (err or out).strip()[-400:]
    try:
        return json.loads(out[out.index("{"):]), ""
    except ValueError as e:
        return None, str(e)


def wanted(st, cfg):
    out = []
    for name, svc in (cfg.get("services") or {}).items():
        img = svc.get("image") or ""
        if TOOL_RE.search(img) and not st.get("start_tools"):
            continue
        if "immich-machine-learning" in img and not PLAN.get("immich_ml"):
            continue
        out.append(name)
    return out


def compose_ps(st):
    """The stack's containers; None: couldn't be asked (never "there are none")."""
    rc, out, _e = run(compose_cmd(st) + ["ps", "-a", "--format", "json"], timeout=60)
    out = out.strip()
    if rc != 0:
        return None
    if not out:
        return []
    try:
        v = json.loads(out)
        return v if isinstance(v, list) else [v]
    except ValueError:
        rows = []
        for line in out.splitlines():
            try:
                rows.append(json.loads(line))
            except ValueError:
                pass
        return rows


def container_of(st, svc):
    rc, out, _e = run(compose_cmd(st) + ["ps", "-a", "-q", svc], timeout=60)
    return out.split()[0] if rc == 0 and out.split() else ""


def match_service(cfg, container):
    for n, s in (cfg.get("services") or {}).items():
        if s.get("container_name") == container:
            return n
    # (with the project's name in front: many apps call their database "db", and each one got the others' dumps)
    proj = cfg.get("name") or ""
    for n in cfg.get("services") or {}:
        if container in (f"{proj}-{n}-1", f"{proj}_{n}_1") or \
                not proj and (container.endswith((f"-{n}-1", f"_{n}_1")) or container == n):   # (an old docker compose: no name)
            return n
    return None


def services_image(cfg, n):
    return ((cfg.get("services") or {}).get(n) or {}).get("image") or ""


def db_kind(image):
    i = image.lower()
    if "mysql" in i or "mariadb" in i:
        return "mysql"
    if "mongo" in i:
        return "mongo"
    return "postgres"


def read_env(path):
    env = {}
    try:
        for line in open(path, encoding="utf-8", errors="replace"):
            line = line.strip()
            if not line or line.startswith("#") or "=" not in line:
                continue
            k, v = line.split("=", 1)
            v = v.strip()
            if len(v) > 1 and v[0] == v[-1] and v[0] in "\"'":
                v = v[1:-1]
            env[k.strip().removeprefix("export ").strip()] = v
    except OSError:
        pass
    return env


def resolve(p, base):
    p = os.path.expanduser(p or "")
    return os.path.normpath(p if p.startswith("/") else os.path.join(base, p))


# ---------------------------------------------------------------- databases
DB_READY = @@DB_READY@@


def wait_db(cid, kind, user, secs=180):
    end = time.time() + secs
    while time.time() < end:
        if kind in DB_READY:
            rc, _o, _e = run(["docker", "exec", cid, "sh", "-c", DB_READY[kind]], timeout=20)
        else:
            rc, _o, _e = run(["docker", "exec", cid, "sh", "-c", "mongosh --quiet --eval 1 || mongo --quiet --eval 1"],
                             timeout=20)
        if rc == 0:
            time.sleep(3)
            return True
        time.sleep(4)
    return False


def load_dump(cid, kind, user, path, immich=False):
    cat = f"gunzip -c {q(path)}" if path.endswith(".gz") else f"cat {q(path)}"
    if kind == "postgres":
        fix = f" | sed {q(SEARCH_PATH_FIX)}" if immich else ""
        cmd = (f"set -o pipefail; {cat}{fix} | docker exec -i {q(cid)} psql --username={q(user or 'postgres')} "
               "--dbname=postgres --quiet --set ON_ERROR_STOP=0")
    elif kind == "mysql":
        inner = 'M=$(command -v mariadb || command -v mysql); MYSQL_PWD="${MYSQL_ROOT_PASSWORD:-$MARIADB_ROOT_PASSWORD}" exec "$M" -uroot'
        cmd = f"set -o pipefail; {cat} | docker exec -i {q(cid)} sh -c {q(inner)}"
    else:
        inner = ('exec mongorestore --archive --gzip ${MONGO_INITDB_ROOT_USERNAME:+--username="$MONGO_INITDB_ROOT_USERNAME" '
                 '--password="$MONGO_INITDB_ROOT_PASSWORD" --authenticationDatabase=admin}')
        cmd = f"set -o pipefail; cat {q(path)} | docker exec -i {q(cid)} sh -c {q(inner)}"
    rc, out, err = run(cmd, timeout=7200)
    errors = [x for x in (out + err).splitlines() if "ERROR" in x]
    return rc, (f"{len(errors)} error line(s), e.g. {errors[0][:160]}" if errors else "no errors"), len(errors)


def db_tables(cid, kind, user, dbname="", every=False):
    """{database: number of tables} (None = it couldn't be asked). every: the database called "postgres" too."""
    out = {}
    if kind == "postgres":
        rc, dbs, _e = run(["docker", "exec", cid, "psql", "-U", user or "postgres", "-d", dbname or "postgres", "-Atc",
                           "select datname from pg_database where not datistemplate" +
                           ("" if every else " and datname <> 'postgres'")], timeout=60)
        if rc:
            return None
        for d in dbs.splitlines():
            rc2, n, _e = run(["docker", "exec", cid, "psql", "-U", user or "postgres", "-d", d, "-Atc",
                              "select count(*) from information_schema.tables where table_schema not in "
                              "('pg_catalog','information_schema')"], timeout=60)
            if rc2 == 0 and n.strip().isdecimal():
                out[d] = int(n.strip())
            elif every:
                return None
    elif kind == "mysql":
        inner = 'M=$(command -v mariadb || command -v mysql); MYSQL_PWD="${MYSQL_ROOT_PASSWORD:-$MARIADB_ROOT_PASSWORD}" exec "$M" -uroot -N'
        sql = (b"select table_schema, count(*) from information_schema.tables where table_schema not in "
               b"('mysql','information_schema','performance_schema','sys') group by table_schema;\n")
        rc, txt, _e = run(["docker", "exec", "-i", cid, "sh", "-c", inner], timeout=60, inp=sql)
        if rc:
            return None
        for line in txt.splitlines():
            p = line.split()
            if len(p) == 2 and p[1].isdecimal():
                out[p[0]] = int(p[1])
    else:
        return None
    return out


def load_checked(cid, kind, user, path, immich=False):
    """Load a dump and look at what came out of it, before the app can make tables of its own: psql carries on after
    errors and ends well, so an empty database counted as loaded."""
    rc, detail, nerr = load_dump(cid, kind, user, path, immich)
    res = {"dump": path, "loaded": rc == 0, "detail": detail, "errors": nerr}
    if rc == 0:
        t = db_tables(cid, kind, user, every=True)
        if t is not None and not sum(t.values()):
            res.update(loaded=False, detail=f"{os.path.basename(path)} was loaded, but there isn't one table in the database "
                                            f"afterwards ({detail})")
    return res


def empty_in_place(src):
    """A database's restored data folder → an empty one at the same place. Returns where the restored one is now."""
    aside, n = src.rstrip("/") + ".from-backup", 2
    while os.path.lexists(aside):          # (checked a second time: the first one stays)
        aside, n = f"{src.rstrip('/')}.from-backup-{n}", n + 1
    st = os.stat(src)
    try:
        os.rename(src, aside)
        os.makedirs(src, exist_ok=True)
        try:      # (a database that runs as a user of its own couldn't write into root's new folder)
            os.chown(src, st.st_uid, st.st_gid)
            os.chmod(src, st.st_mode & 0o7777)
        except OSError:
            pass
        return aside
    except OSError:
        pass
    # (it's a mount itself — the full restore's data disk, a shared folder — and can't be renamed: an empty folder goes over it)
    os.makedirs(DR + "/fresh", exist_ok=True)
    new = tempfile.mkdtemp(dir=DR + "/fresh")
    os.chown(new, st.st_uid, st.st_gid)
    os.chmod(new, st.st_mode & 0o7777)
    rc, _o, err = run(["mount", "--bind", new, src])
    if rc:
        raise OSError(f"{src} couldn't be emptied for the dump: {err.strip()[-160:]}")
    return "still in the restored data, under an empty folder"


def fresh_data(svc_cfg, notes):
    """A database service with a dump starts empty: its restored data folder is moved aside."""
    for v in svc_cfg.get("volumes") or []:
        if not isinstance(v, dict) or v.get("type") != "bind":
            continue
        tgt, src = v.get("target", ""), v.get("source", "")
        if tgt.rstrip("/") in ("/var/lib/postgresql/data", "/var/lib/postgresql", "/var/lib/mysql", "/data/db") \
                and os.path.isdir(src) and os.listdir(src):
            where = empty_in_place(src)
            notes.append(f"its database files from the backup were moved aside ({where}) — the dump is "
                         "loaded into a fresh one")


def newest_dump(d):
    files = []
    for pat in d.get("globs") or []:
        files += glob.glob(pat)
    files = [f for f in files if os.path.isfile(f) and ".part" not in f]
    return max(files, key=os.path.getmtime) if files else ""


# ---------------------------------------------------------------- checks
def wait_up(st, secs=300):
    end = time.time() + secs
    rows = []
    while True:
        rows = compose_ps(st)
        busy = rows is None or [r for r in rows if r.get("State") not in ("running", "exited") or r.get("Health") == "starting"]
        if not busy or time.time() > end:
            return rows
        time.sleep(5)


def probe(port, path="/"):
    try:
        with urllib.request.urlopen(f"http://127.0.0.1:{port}{path}", timeout=10) as r:
            return r.status, r.read(2000).decode("utf-8", "replace")
    except urllib.error.HTTPError as e:
        return e.code, ""
    except Exception as e:  # noqa: BLE001
        return 0, str(e)[:120]


def one_shot_done(cfg, r):
    """A container that did its one job (a migration, a permissions fix) and ended well: not a problem."""
    svc = ((cfg or {}).get("services") or {}).get(r.get("Service")) or {}
    again = svc.get("restart") or ((svc.get("deploy") or {}).get("restart_policy") or {}).get("condition") or "no"
    return r.get("State") == "exited" and str(r.get("ExitCode")) == "0" and again not in ("always", "unless-stopped", "any")


def wants_one(svc):
    """Should this service have a container at all (not one its compose file scales to none)?"""
    return svc.get("scale", (svc.get("deploy") or {}).get("replicas", 1)) != 0


def summarize(st, res, cfg=None, svcs=()):
    rows = wait_up(st)
    if rows is None:
        res["notes"].append("docker compose couldn't say what runs, so nothing is proven about this stack")
        rows, svcs = [], ()
    res["containers"] = [{"name": r.get("Name", ""), "service": r.get("Service", ""), "state": r.get("State", ""),
                          "health": r.get("Health", ""), "done": one_shot_done(cfg, r)} for r in rows]
    for r in rows:
        for p in r.get("Publishers") or []:
            if p.get("PublishedPort") and p.get("Protocol", "tcp") == "tcp" and \
                    {"service": r.get("Service"), "port": p["PublishedPort"]} not in res["ports"]:
                res["ports"].append({"service": r.get("Service"), "port": p["PublishedPort"]})
    for p in res["ports"]:
        code, _b = probe(p["port"])
        p["http"] = code
    bad = [c for c in res["containers"] if not c["done"] and (c["state"] != "running" or c["health"] == "unhealthy")]
    # (one that was never made isn't in the list: the stack was called fine without it)
    never = [n for n in svcs if n not in {c["service"] for c in res["containers"]} and wants_one((cfg or {}).get("services", {}).get(n) or {})]
    res["ok"] = any(c["state"] == "running" for c in res["containers"]) and not bad and not never and \
        all(d.get("loaded", True) for d in res["dbs"])
    if never:
        res["notes"].append("never started: " + ", ".join(never))
    if bad:
        res["notes"].append("not running / unhealthy: " + ", ".join(f"{c['service']} ({c['state']}"
                                                                    f"{', ' + c['health'] if c['health'] else ''})"
                                                                    for c in bad))
        for c in bad[:3]:
            _rc, o, e = run(["docker", "logs", "--tail", "15", c["name"]], timeout=30)
            res.setdefault("logs", {})[c["service"]] = (o + e)[-1500:]


# ---------------------------------------------------------------- stacks
def run_stack(st):
    t0 = time.time()
    res = {"name": st["name"], "dir": st["dir"], "ok": False, "containers": [], "dbs": [], "notes": [], "ports": [],
           "immich": None, "from_host": bool(st.get("from_host"))}
    if not os.path.exists(st["file"]):
        res["notes"].append("its compose file isn't here — it wasn't in the backup")
        return res
    cfg, err = stack_config(st)
    if cfg is None:
        res["notes"].append("docker compose can't read it: " + err)
        return res
    svcs = wanted(st, cfg)
    skipped = [n for n in cfg.get("services") or {} if n not in svcs]
    if skipped:
        res["notes"].append("not started on purpose (backup / sync / update tools, or switched off): " + ", ".join(skipped))
        if not svcs:      # (compose takes "no names" as "all of them": it started exactly what it said it wouldn't)
            res.update(ok=True, secs=round(time.time() - t0))
            return res
    run(compose_cmd(st) + ["down", "-v", "--remove-orphans"], timeout=300)
    if st.get("immich"):
        run_immich(st, cfg, svcs, res)
    else:
        for n in svcs:
            if DB_RE.search(services_image(cfg, n)) and not any(match_service(cfg, d.get("container", "")) == n
                                                           for d in st.get("dumps") or []):
                res["notes"].append(f"{n}: no database dump of it was found - it started with whatever database files the backup has, "
                                    "which may be inconsistent (a dump: the job's Before & After steps)")
        for d in st.get("dumps") or []:
            svc = match_service(cfg, d.get("container", "")) or d.get("service")
            if not svc or svc not in svcs:
                continue
            dump = newest_dump(d)
            if not dump:
                res["dbs"].append({"service": svc, "loaded": False, "detail": "no dump found in the restored files"})
                continue
            fresh_data(cfg["services"][svc], res["notes"])
            run(compose_cmd(st) + ["up", "-d", svc], timeout=600)
            cid = container_of(st, svc)
            kind = d.get("type") or db_kind(cfg["services"][svc].get("image", ""))
            if not wait_db(cid, kind, d.get("user")):
                res["dbs"].append({"service": svc, "dump": dump, "loaded": False, "detail": "the database didn't start"})
                continue
            log(f"loading {os.path.basename(dump)} into {svc}")
            res["dbs"].append({"service": svc, **load_checked(cid, kind, d.get("user"), dump)})
        rc, out, err = run(compose_cmd(st) + ["up", "-d", *svcs], timeout=1800)
        if rc:
            res["notes"].append("starting it reported: " + (err or out).strip()[-400:])
    summarize(st, res, cfg, svcs)
    for n in svcs:
        img = (cfg["services"][n].get("image") or "")
        if DB_RE.search(img):
            cid = container_of(st, n)
            env = (cfg["services"][n].get("environment") or {})
            user = env.get("POSTGRES_USER") or "postgres" if isinstance(env, dict) else "postgres"
            if cid:
                t = db_tables(cid, db_kind(img), user)
                if t:
                    res["dbs"].append({"service": n, "tables": t, "check": True})
    res["secs"] = round(time.time() - t0)
    return res


def immich_oauth_off(st, cfg, srv, cid_db, user, dbname):
    """Rehearsal only: OAuth can't reach its login server from the sandbox — switch it off, password login on."""
    env = (cfg["services"].get(srv) or {}).get("environment") or {}
    cfile = env.get("IMMICH_CONFIG_FILE") if isinstance(env, dict) else None
    if cfile:
        for v in (cfg["services"][srv].get("volumes") or []):
            t = v.get("target", "") if isinstance(v, dict) else ""
            if t and (cfile == t or cfile.startswith(t.rstrip("/") + "/")):
                host = v.get("source", "") + cfile[len(t.rstrip("/")):]
                try:
                    with open(host) as fh:
                        c = json.load(fh)
                    was = bool((c.get("oauth") or {}).get("enabled"))
                    c.setdefault("oauth", {})["enabled"] = False
                    c.setdefault("passwordLogin", {})["enabled"] = True
                    with open(host, "w") as fh:
                        json.dump(c, fh, indent=2)
                    return f"OAuth {'was on — switched off' if was else 'was off'}, password login on (its config file)"
                except (OSError, ValueError) as e:
                    return f"its config file couldn't be changed: {e}"
    sql = ("UPDATE system_metadata SET value = jsonb_set(jsonb_set(value::jsonb, '{oauth,enabled}', 'false'::jsonb, "
           "true), '{passwordLogin,enabled}', 'true'::jsonb, true) WHERE key = 'system-config' "
           "RETURNING 1")
    _rc, before, _e = run(["docker", "exec", cid_db, "psql", "-U", user, "-d", dbname, "-Atc",
                           "select value->'oauth'->>'enabled' from system_metadata where key = 'system-config'"],
                          timeout=60)
    rc, out, err = run(["docker", "exec", cid_db, "psql", "-U", user, "-d", dbname, "-Atc", sql], timeout=60)
    if rc:
        return "OAuth setting couldn't be changed: " + (err or out).strip()[-200:]
    return ("OAuth was on — switched off for the rehearsal, password login on" if before.strip() == "true"
            else "OAuth was off (password login works as usual)")


def run_immich(st, cfg, svcs, res):
    env = read_env(os.path.join(st["dir"], ".env"))
    services = cfg.get("services") or {}
    svc_db = next((n for n, s in services.items() if DB_RE.search(s.get("image") or "")), None)
    svc_srv = next((n for n, s in services.items() if "immich-server" in (s.get("image") or "")), None)
    user = env.get("DB_USERNAME") or "postgres"
    dbname = env.get("DB_DATABASE_NAME") or "immich"
    upload = resolve(env.get("UPLOAD_LOCATION") or "./library", st["dir"])
    dbdata = resolve(env.get("DB_DATA_LOCATION") or "./postgres", st["dir"])
    im = {"oauth": "", "ping": False, "assets": None, "missing": None, "missing_examples": [], "admin_password": "",
          "dump": ""}
    res["immich"] = im
    dumps = glob.glob(upload + "/backups/immich-db-backup-*.sql.gz") + glob.glob(upload + "/backups/*.sql.gz")
    for d in st.get("dumps") or []:
        # (Immich's own database only: the newest dump of ANY app was loaded as Immich's)
        x = newest_dump(d) if svc_db and match_service(cfg, d.get("container", "")) == svc_db else ""
        if x:
            dumps.append(x)
    dumps = sorted(set(dumps), key=os.path.getmtime)
    if not svc_db or not svc_srv:
        res["notes"].append("this doesn't look like a standard Immich stack (no database or server service)")
    run(compose_cmd(st) + ["create", *svcs], timeout=900)
    if dumps and svc_db:
        if os.path.isdir(dbdata) and os.listdir(dbdata):
            where = empty_in_place(dbdata)
            res["notes"].append(f"Immich's database files from the backup were moved aside ({where})")
        os.makedirs(dbdata, exist_ok=True)
        run(compose_cmd(st) + ["up", "-d", svc_db], timeout=600)
        cid = container_of(st, svc_db)
        if wait_db(cid, "postgres", user):
            im["dump"] = dumps[-1]
            log(f"loading Immich's database from {os.path.basename(dumps[-1])} (Immich's documented restore steps)")
            res["dbs"].append({"service": svc_db, **load_checked(cid, "postgres", user, dumps[-1], immich=True)})
        else:
            res["dbs"].append({"service": svc_db, "loaded": False, "detail": "the database didn't start"})
    elif svc_db:
        res["notes"].append("no database dump found (Immich keeps them in UPLOAD_LOCATION/backups) — starting from the "
                            "database files in the backup, which may be inconsistent")
        run(compose_cmd(st) + ["up", "-d", svc_db], timeout=600)
    cid_db = container_of(st, svc_db) if svc_db else ""
    if cid_db and wait_db(cid_db, "postgres", user, 120):
        im["oauth"] = immich_oauth_off(st, cfg, svc_srv, cid_db, user, dbname)
    rc, out, err = run(compose_cmd(st) + ["up", "-d", *svcs], timeout=1800)
    if rc:
        res["notes"].append("starting it reported: " + (err or out).strip()[-400:])
    summarize(st, res, cfg, svcs)
    port = next((p["port"] for p in res["ports"] if p["service"] == svc_srv), 2283)
    im["port"] = port
    end = time.time() + 420
    while time.time() < end:
        code, body = probe(port, "/api/server/ping")
        if code == 200 and "pong" in body:
            im["ping"] = True
            break
        time.sleep(6)
    cid_srv = container_of(st, svc_srv) if svc_srv else ""
    if cid_srv and im["ping"]:
        _rc, o, e = run(["docker", "exec", "-i", cid_srv, "immich-admin", "reset-admin-password"], timeout=120,
                        inp=b"\n\n")
        m = re.search(r"(?:updated to|password is|new password)[^:]*:\s*(\S+)", o + e, re.I)
        im["admin_password"] = m.group(1) if m else ""
        if not m:
            im["admin_note"] = (o + e).strip()[-200:]
    if cid_db:
        paths = ""
        for table in ("asset", "assets"):
            rc, paths, _e = run(["docker", "exec", cid_db, "psql", "-U", user, "-d", dbname, "-At", "-c",
                                 f'select "originalPath" from "{table}"'], timeout=600)
            if rc == 0:
                break
        if rc == 0 and cid_srv:
            check = ('n=0; m=0; while IFS= read -r p; do [ -n "$p" ] || continue; n=$((n+1)); '
                     'if [ ! -e "$p" ]; then m=$((m+1)); [ $m -le 15 ] && echo "MISSING $p"; fi; done; '
                     'echo "TOTAL $n MISSING $m"')
            _rc, o, _e = run(["docker", "exec", "-i", cid_srv, "sh", "-c", check], timeout=3600, inp=paths.encode())
            mm = re.search(r"TOTAL (\d+) MISSING (\d+)", o)
            if mm:
                im["assets"], im["missing"] = int(mm.group(1)), int(mm.group(2))
                im["missing_examples"] = [x[8:] for x in o.splitlines() if x.startswith("MISSING ")]
    if im["missing"]:
        res["ok"] = False
    if not im["assets"]:      # (an empty library proves nothing: "0 photos - all files present")
        res["ok"] = False
        res["notes"].append("no photos or videos were found in Immich's database, so nothing is proven about them")
    if not im["ping"]:
        res["ok"] = False
        res["notes"].append("Immich's web server didn't answer /api/server/ping")


# ---------------------------------------------------------------- run
def isolate():
    iso = REPORT["isolation"]
    _rc, routes, _e = run(["ip", "route", "show", "default"])
    if routes.strip():
        run("ip route del default")
        iso["default_route_removed"] = True
    run(f"iptables -A OUTPUT -d {HOST_IP} -m conntrack --ctstate NEW -j REJECT")
    run(f"iptables -I OUTPUT 1 -d {HOST_IP} -p udp --dport 67 -j ACCEPT")
    run(f"iptables -I DOCKER-USER -d {HOST_IP} -m conntrack --ctstate NEW -j REJECT")
    leaks = []
    for name, cmd in (("internet (1.1.1.1)", "curl -s -m 5 -o /dev/null https://1.1.1.1"),
                      ("internet by name", "curl -s -m 5 -o /dev/null https://example.com"),
                      ("this computer's ssh", f"timeout 4 bash -c '</dev/tcp/{HOST_IP}/22'")):
        rc, _o, _e = run(cmd, timeout=15)
        if rc == 0:
            leaks.append(name)
    iso["leaks"] = leaks
    iso["ok"] = not leaks
    return not leaks


def mount_shares():
    for s in SHARES:
        if os.path.ismount(s["target"]):
            continue
        ro = f"{DR}/ro/{s['tag']}"
        os.makedirs(ro, exist_ok=True)
        rec = {"target": s["target"], "kind": s.get("kind", ""), "source": s.get("label", ""), "ok": False,
               "overlay": bool(s.get("overlay", True))}
        rc, _o, err = run(["mount", "-t", "virtiofs", "-o", "ro", s["tag"], ro])
        if rc:
            rec["error"] = err.strip()[-200:]
            REPORT["shares"].append(rec)
            continue
        tgt = s["target"]
        os.makedirs(tgt, exist_ok=True)
        if s.get("overlay", True):
            up = f"{DR}/rw/{s['tag']}"
            os.makedirs(up + "/upper", exist_ok=True)
            os.makedirs(up + "/work", exist_ok=True)
            rc, _o, err = run(["mount", "-t", "overlay", "overlay", "-o",
                               f"lowerdir={ro},upperdir={up}/upper,workdir={up}/work", tgt])
        else:
            rc, _o, err = run(["mount", "--bind", ro, tgt])
            if rc == 0:
                run(["mount", "-o", "remount,bind,ro", tgt])
        rec["ok"] = rc == 0
        if rc:
            rec["error"] = err.strip()[-200:]
        else:
            _r, n, _e = run(f"find {q(ro)} -maxdepth 3 | head -2000 | wc -l", timeout=120)
            rec["entries_seen"] = int(n.strip() or 0)
        REPORT["shares"].append(rec)


def disable_restored():
    """Every backup job, sync and schedule that came back with the restored files is switched off."""
    for f in glob.glob("/home/*/.config/backupmanager/state.json") + glob.glob("/root/.config/backupmanager/state.json"):
        try:
            with open(f) as fh:
                st = json.load(fh)
        except (OSError, ValueError):
            continue
        n = 0
        for key in ("restic_jobs", "backup_jobs", "backrest_jobs", "syncs", "snapshot_jobs", "replications", "pbs_jobs",
                    "monitors", "cfgbak_jobs", "rsync_jobs"):
            for j in st.get(key) or []:
                if isinstance(j, dict):
                    j["timer_enabled"] = False
                    j["enabled"] = False
                    n += 1
        st["status_web"] = {**(st.get("status_web") or {}), "enabled": False}
        with open(f, "w") as fh:
            json.dump(st, fh, indent=1)
        REPORT["disabled"].append(f"{n} backup job(s), sync(s) and schedule(s) in the restored backupmanager settings "
                                  f"({f}) — all switched off")
    timers = glob.glob("/home/*/.config/systemd/user/*.timer") + glob.glob("/root/.config/systemd/user/*.timer") + \
        glob.glob("/home/*/.config/systemd/user/*.service")
    for u in timers:
        os.rename(u, u + ".off-in-rehearsal")
    if timers:
        REPORT["disabled"].append(f"{len(timers)} restored systemd unit(s) and timer(s) in home folders renamed "
                                  "(*.off-in-rehearsal) so they can't start")
    for f in glob.glob("/home/*/.config/rclone/rclone.conf") + glob.glob("/root/.config/rclone/rclone.conf"):
        os.rename(f, f + ".off-in-rehearsal")
        REPORT["disabled"].append(f"rclone's settings ({f}) renamed, so nothing in the sandbox can use your remotes")
    if os.path.isdir(DR + "/from-backup"):
        REPORT["notes"].append(f"system folders from the backup (e.g. /etc, crontabs) are in {DR}/from-backup to compare "
                               "— not active")


def cmd_images():
    imgs = []
    for st in PLAN.get("stacks", []):
        if not st.get("start", True) or not os.path.exists(ROOT + st["file"]):
            continue
        cfg, err = stack_config(st)
        if cfg is None:
            log(f"{st['name']}: {err}")
            print("!" + re.sub(r"[^\w.-]+", "_", st["name"]))      # (said in the report: its images can't be fetched later)
            continue
        for n in wanted(st, cfg):
            i = (cfg["services"][n].get("image") or "").strip()
            if i and i not in imgs:
                imgs.append(i)
            if not i:
                log(f"{st['name']}: service {n} is built from source (build:) — not supported in the rehearsal")
    print("\n".join(imgs))
    return 0


SCRATCH_RESULT = DR + "/restore-result.json"
GUIDE = DR + "/RESTORE-GUIDE.txt"


def scratch_sources():
    return [(si, src) for si, src in enumerate(PLAN.get("sources") or [])
            if any(it.get("src") == si and it["action"] == "scratch" for it in PLAN.get("items") or [])]


def cmd_prepare():
    log("cutting the VM off and checking that it is")
    if not isolate():
        print("STOPPED: the VM can still reach " + ", ".join(REPORT["isolation"]["leaks"]))
        write_report(2)
        return 2
    mount_shares()
    with open(DR + "/prepare.json", "w") as fh:
        json.dump({"isolation": REPORT["isolation"], "shares": REPORT["shares"]}, fh)
    lines = ["RESTORE FROM SCRATCH — as if this were a new computer after a disaster", "",
             "This VM has none of your backup logins. Your backups are reachable through a READ-ONLY gateway on this VM's",
             "own localhost (through the ssh connection from your real computer): it serves your real repositories,",
             "but refuses anything that would change or delete something.", "",
             "What you need: each repository's password (from your password sheet / password manager).", "",
             "The easy way:    sudo dr-restore", "", "By hand (what dr-restore does):"]
    for si, src in scratch_sources():
        items = [it for it in PLAN["items"] if it.get("src") == si and it["action"] == "scratch"]
        lines += ["", f"  {src['label']} — restore point {src.get('short_id', '')} from {src.get('time', '')[:16]}",
                  f"    export RESTIC_REPOSITORY=rest:http://127.0.0.1:{8900 + si}/",
                  "    restic --no-lock snapshots                 # asks for the password",
                  f"    sudo restic -r rest:http://127.0.0.1:{8900 + si}/ --no-lock restore {src.get('short_id', 'latest')} --target /dr/scratch/{si} "
                  + " ".join("--include " + q(literal(p)) for it in items[:6] for p in (it.get("files_only") or [it["path"]])[:3])
                  + (" …" if len(items) > 6 else "")]
    lines += ["", "When you're done, log out (exit): everything is then started and checked, and the report says how it",
              "went. Big folders marked 'share' are already here, read-only.", ""]
    with open(GUIDE, "w") as fh:
        fh.write("\n".join(lines))
    os.chmod(GUIDE, 0o644)
    with open("/usr/local/bin/dr-restore", "w") as fh:
        fh.write("#!/bin/sh\nexec python3 /dr/dr-inside.py restore\n")
    os.chmod("/usr/local/bin/dr-restore", 0o755)
    print("\n".join(lines))
    return 0


def restic_ver():
    _rc, out, _e = run(["restic", "version"])
    m = re.search(r"restic (\d+)\.(\d+)", out)
    return (int(m.group(1)), int(m.group(2))) if m else (0, 0)


def cmd_restore():
    """You restore, with only the repository passwords — like on a new computer."""
    try:
        with open(SCRATCH_RESULT) as fh:
            result = json.load(fh)
    except (OSError, ValueError):
        result = {}
    for si, src in scratch_sources():
        key = str(si)
        if result.get(key, {}).get("ok"):
            print(f"✅ {src['label']} is already restored.")
            continue
        items = [it for it in PLAN["items"] if it.get("src") == si and it["action"] == "scratch"]
        env = {**os.environ, "RESTIC_REPOSITORY": f"rest:http://127.0.0.1:{8900 + si}/"}
        rec = {"label": src["label"], "ok": False, "tries": 0}
        print(f"\n🔑 {src['label']} — {len(items)} folder(s) from {src.get('time', '')[:16]}")
        while rec["tries"] < 3:
            pw = getpass.getpass("   Its repository password: ")
            rec["tries"] += 1
            env["RESTIC_PASSWORD"] = pw
            rc, _o, err = run_env(["restic", "--no-lock", "cat", "config"], env, 120)
            if rc == 0:
                rec["password_ok"] = True
                break
            print("   ❌ " + (err.strip().splitlines() or ["that didn't open it"])[-1][:160])
        if not rec.get("password_ok"):
            rec["error"] = "the repository couldn't be opened with the password given"
            result[key] = rec
            continue
        incl = [p for it in items for p in (it.get("files_only") or [it["path"]])]
        tgt = f"{DR}/scratch/{si}"
        os.makedirs(tgt, exist_ok=True)
        t0 = time.time()
        if restic_ver() >= (0, 17):
            with open(DR + "/incl.txt", "w") as fh:
                fh.write("\n".join(literal_line(p) for p in incl) + "\n")
            cmd = ["restic", "--no-lock", "restore", src["snap_id"], "--target", tgt, "--include-file", DR + "/incl.txt"]
        else:
            cmd = ["restic", "--no-lock", "restore", src["snap_id"], "--target", tgt] + \
                [a for p in incl for a in ("--include", literal(p))]
        print("   restoring… (restic's own progress below)", flush=True)
        r = subprocess.run(cmd, env=env)
        rec["secs"] = round(time.time() - t0)
        rec["rc"] = r.returncode
        rec["ok"] = r.returncode in (0, 3)
        missing, bad = [], []
        for it in items:
            for p in it.get("files_only") or [it["path"]]:
                got = tgt + p
                if not os.path.lexists(got):
                    missing.append(p)
                    continue
                t = it["target"] + p[len(it["path"]):] if p.startswith(it["path"]) else p
                dest = t if is_safe(t) else DR + "/from-backup" + t
                os.makedirs(os.path.dirname(dest), exist_ok=True)
                bad += move_in(got, dest)
        if missing or bad:
            rec["ok"] = False
            rec["problem"] = "; ".join(([f"{len(missing)} of {len(incl)} didn't come back, e.g. {missing[0]}"] if missing else []) +
                                       ([f"couldn't put {len(bad)} in place, e.g. {bad[0]}"] if bad else []))
            print("   ⚠️ " + rec["problem"])
        if bad:      # (what's not in its place yet is only here)
            print(f"   The restored files that couldn't be moved are still in {tgt}")
        else:
            run(["rm", "-rf", tgt], timeout=3600)
        _rc, du, _e = run(f"du -sb {' '.join(q(i['target']) for i in items if os.path.exists(i['target']))} "
                          "2>/dev/null | awk '{s+=$1} END {print s+0}'", timeout=3600)
        rec["bytes"] = int((du.strip() or "0").split()[0]) if du.strip() else 0
        result[key] = rec
        print(f"   {'✅' if rec['ok'] else '⚠️'} done in {rec['secs']} s (restic exit code {r.returncode})")
    with open(SCRATCH_RESULT, "w") as fh:
        json.dump(result, fh, indent=1)
    print("\nLog out (exit) when you're ready: everything is then started and checked.")
    return 0


def run_env(cmd, env, timeout=900):
    try:
        r = subprocess.run(cmd, env=env, capture_output=True, timeout=timeout)
        return r.returncode, r.stdout.decode("utf-8", "replace"), r.stderr.decode("utf-8", "replace")
    except (subprocess.TimeoutExpired, OSError) as e:
        return 1, "", str(e)


def cmd_run():
    log("cutting the VM off and checking that it is")
    if not isolate():
        REPORT["notes"].append("STOPPED: the VM could still reach " + ", ".join(REPORT["isolation"]["leaks"]) +
                               " — nothing of yours was started")
        return write_report(2)
    if PLAN.get("mode") == "full":
        log("putting the fully restored files in place")
        place_full()
    REPORT["notes"] += load("placed.json", {}).get("why") or []
    log("mounting the shared folders (read-only)")
    mount_shares()
    try:
        with open(SCRATCH_RESULT) as fh:
            REPORT["scratch"] = json.load(fh)
    except (OSError, ValueError):
        if scratch_sources():
            REPORT["scratch"] = {}
    log("switching off the restored backup jobs, syncs and timers")
    disable_restored()
    for st in PLAN.get("stacks", []):
        if not st.get("start", True):
            continue
        log(f"stack {st['name']}")
        try:
            REPORT["stacks"].append(run_stack(st))
        except Exception as e:  # noqa: BLE001
            REPORT["stacks"].append({"name": st["name"], "ok": False, "notes": [f"the rehearsal failed here: {e}"],
                                     "containers": [], "dbs": [], "ports": []})
    return write_report(0)


def write_report(rc):
    REPORT["finished"] = time.time()
    with open(DR + "/report.json", "w") as fh:
        json.dump(REPORT, fh, indent=1)
    os.chmod(DR + "/report.json", 0o644)
    return rc


if __name__ == "__main__":
    cmd = (sys.argv[1:] or ["run"])[0]
    sys.exit({"place": cmd_place, "images": cmd_images, "run": cmd_run, "prepare": cmd_prepare,
              "restore": cmd_restore}.get(cmd, cmd_run)())
'''.replace("@@DB_READY@@", repr(DB_READY_SH))


def dr_slug(name: str) -> str:
    return re.sub(r"[^a-z0-9-]+", "-", name.lower()).strip("-")[:24] or "rehearsal"


def dr_ctx(state: dict, src: dict) -> dict | None:
    """The repository context of a plan's source (no secrets written anywhere — built when it runs)."""
    kind, name, idx = src["kind"], src["job"], int(src.get("idx", 1))
    if kind == "backrest":
        job = next((j for j in state.get("backrest_jobs", []) if j["name"] == name), None)
        if not job:
            return None
        d = br_dests(job)[min(idx, len(br_dests(job))) - 1]
        # root's own files (rclone copy, the address with its login): nothing secret on the command line
        with contextlib.suppress(Exception):
            br_ensure_root_files(d)   # (a plan from an older version: root's copies first)
        ctx = _br_drill_ctx(d, job)
        ctx.update(sudo=True, maps=d.get("maps") or job.get("maps") or [], name=d["name"],
                   label=f"{job['plan_id']} (Backrest)")
        return ctx
    if kind == "restic":
        job = next((j for j in state.get("restic_jobs", []) if j["name"] == name), None)
        if not job:
            return None
        repos = restic_repos(job)
        i = min(idx, len(repos)) - 1
        r = repos[i]
        # this job's own backups from this computer, tagged exactly as its script tags them (a copy-mode destination
        # holds destination 1's snapshots) — a shared repository's newest backup may be another job's
        tags = [x.get("tag") or job["name"] for x in repos]
        copy = i > 0 and r.get("mode") == "copy" and not repos[0].get("disabled")
        return {"kind": "restic", "repo": r["repo"], "pass_file": r["password_file"], "sudo": False,
                "env": read_env_file(r.get("env_file", "")), "env_file": r.get("env_file", ""), "flags": [],
                "filter": ["--tag", tags[0] if copy else tags[i], "--host", (repos[0] if copy else r).get("host") or socket.gethostname()], "maps": [],
                "name": name, "label": name}
    job = next((j for j in state.get("backup_jobs", []) if j["name"] == name and j.get("engine", "borg") == kind), None)
    if not job or kind not in ("borg", "kopia"):
        return None
    r = restic_repos(job)[min(idx, len(restic_repos(job))) - 1]
    if kind == "borg":
        envd = {"BORG_REPO": r["repo"], "BORG_RSH": "ssh -o BatchMode=yes", "BORG_RELOCATED_REPO_ACCESS_IS_OK": "yes",
                "BORG_PASSCOMMAND": f"cat {shlex.quote(r['password_file'])}"}
    else:
        try:
            pw = Path(r["password_file"]).read_text().strip()
        except OSError:
            pw = ""
        envd = {"KOPIA_CONFIG_PATH": str(kopia_config_path(job, r["repo"])), "KOPIA_PASSWORD": pw,
                "KOPIA_CHECK_FOR_UPDATES": "false"}
    return {"kind": kind, "repo": r["repo"], "pass_file": r.get("password_file", ""), "sudo": False, "env": {},
            "envd": envd, "flags": [], "filter": [], "maps": [], "name": name, "label": f"{name} ({kind})",
            "script": str(backup_script_path(kind, name)), "repo_index": idx, "sources": job_sources(job),
            "prefix": r.get("tag") or name, "imported": bool(r.get("import_existing"))}


def dr_sources(state: dict) -> list[tuple[str, dict, list[str]]]:
    """(kind, job, destination labels) of every job a rehearsal can restore from."""
    out = [("restic", j, [r["repo"] for r in restic_repos(j)]) for j in state.get("restic_jobs", [])]
    out += [("backrest", j, [d.get("uri", "") for d in br_dests(j)]) for j in state.get("backrest_jobs", [])]
    out += [(j.get("engine", "borg"), j, [r["repo"] for r in restic_repos(j)]) for j in state.get("backup_jobs", [])
            if j.get("engine", "borg") in ("borg", "kopia")]
    return out


def restic_include_line(path: str) -> str:
    """A real name as a line of restic's --include-file: restic trims each line and reads $NAME in it ($$ is a plain $)."""
    p = restic_literal(path).replace("$", "$$").replace("\n", "?")
    return p[:-1] + "[" + p[-1] + "]" if p[-1:].isspace() else p


def dr_walk(ctx: dict, snap: dict) -> tuple[list[tuple[str, str, int]], str]:
    """Every file and folder in a snapshot: (path, 'dir'|'file', size)."""
    kind = ctx.get("kind", "restic")
    out: list[tuple[str, str, int]] = []
    if kind == "restic":
        rc, txt = _run_quiet(restic_ctx_cmd(ctx, "ls", "--json", snap["id"]), timeout=7200)
        for n in restic_json_lines(txt):
            if n.get("struct_type", "node") == "node" and "path" in n and n.get("type") != "socket":   # (a socket is never restored)
                out.append((n["path"], "dir" if n.get("type") == "dir" else "file", int(n.get("size") or 0)))
        return out, "" if rc == 0 else txt[-400:]
    if kind == "borg":
        rc, txt = _run_quiet(["borg", "list", "--json-lines", f"::{snap['id']}"], env=_ctx_env(ctx), timeout=7200)
        for line in txt.splitlines():
            try:
                it = json.loads(line)
            except ValueError:
                continue
            if not isinstance(it, dict):
                continue
            out.append(("/" + it.get("path", "").lstrip("/"), "dir" if it.get("type") == "d" else "file",
                        int(it.get("size") or 0)))
        return out, "" if rc == 0 else txt[-400:] or "borg gave no answer"
    src = (snap.get("paths") or ["/"])[0].rstrip("/") or "/"
    rc, txt = _run_quiet(["kopia", "ls", "-l", "-r", snap["root"]], env=_ctx_env(ctx), timeout=7200)
    for line in txt.splitlines():
        m = re.match(r"^(\S+)\s+(\d+)\s+(\d{4}-\d\d-\d\d \d\d:\d\d:\d\d)\s+\S+\s+\S+\s+(.+)$", line)
        if m:
            name = m.group(4).rstrip("/")
            out.append((src.rstrip("/") + "/" + name, "dir" if m.group(1).startswith("d") else "file", int(m.group(2))))
    return out, "" if rc == 0 else txt[-400:] or "kopia gave no answer"


def dr_read(ctx: dict, snap: dict, path: str) -> str | None:
    """A small file's text from a snapshot (compose files, .env)."""
    kind = ctx.get("kind", "restic")
    try:
        if kind == "restic":
            rc, txt = _run_quiet(restic_ctx_cmd(ctx, "dump", snap["id"], path), timeout=300)
        elif kind == "borg":
            r = subprocess.run(["borg", "extract", "--stdout", f"::{snap['id']}", path.lstrip("/")], capture_output=True,
                               text=True, errors="replace", env=_ctx_env(ctx), timeout=300)
            rc, txt = r.returncode, r.stdout
        else:
            src = (snap.get("paths") or ["/"])[0].rstrip("/")
            r = subprocess.run(["kopia", "show", snap["root"] + path[len(src):]], capture_output=True, text=True,
                               errors="replace", env=_ctx_env(ctx), timeout=300)
            rc, txt = r.returncode, r.stdout
    except (OSError, subprocess.TimeoutExpired):
        return None
    return txt if rc == 0 else None


def dr_sizes(entries: list[tuple[str, str, int]]) -> tuple[dict[str, int], dict[str, list[str]]]:
    """Folder → total size below it; folder → its sub-folders."""
    sizes: dict[str, int] = {}
    kids: dict[str, set] = {}
    for path, typ, size in entries:
        p = "/" + path.strip("/")
        parts = p.split("/")
        for i in range(1, len(parts) if typ == "file" else len(parts) + 1):
            d = "/".join(parts[:i]) or "/"
            sizes[d] = sizes.get(d, 0) + (size if typ == "file" else 0)
            if i > 1:
                parent = "/".join(parts[:i - 1]) or "/"
                kids.setdefault(parent, set()).add(d)
    return sizes, {k: sorted(v) for k, v in kids.items()}


def dr_plan_items(entries: list[tuple[str, str, int]], roots: list[str], skip: set[str], threshold: int,
                  stack_dirs: set[str] = frozenset(), most: int = 2000) -> list[dict]:
    """What to do with each folder: 'restore' (copied into the VM), 'share' (read-only, too big) or 'skip'.
    A big folder is shared whole — unless a container stack or database files are inside: then it's looked into, its
    small parts restored and its big parts shared. most: how many files lying directly in such a folder can be named
    (they go on a command line, or with a newer restic in a list); more than that are left out, counted in "more"."""
    sizes, kids = dr_sizes(entries)
    files_in: dict[str, list[tuple[str, int]]] = {}
    for path, typ, size in entries:
        if typ == "file":
            p = "/" + path.strip("/")
            files_in.setdefault(os.path.dirname(p), []).append((p, size))
    out: list[dict] = []

    def inside(d: str, ps) -> bool:
        return any(s == d or s.startswith(d.rstrip("/") + "/") for s in ps)

    def visit(d: str, depth: int) -> None:
        sz = sizes.get(d, 0)
        if d in skip:
            out.append({"path": d, "size": sz, "action": "skip", "why": "database files — loaded from a dump instead"})
            return
        if sz < threshold and not inside(d, skip):
            out.append({"path": d, "size": sz, "action": "restore"})
            return
        sub = kids.get(d, [])
        if not sub or depth >= 6 or not (inside(d, skip) or inside(d, stack_dirs)):
            out.append({"path": d, "size": sz, "action": "share"})
            return
        loose = files_in.get(d, [])
        if loose:
            out.append({"path": d, "size": sum(s for _p, s in loose[:most]), "action": "restore",
                        "files_only": [p for p, _s in loose[:most]]})
            if len(loose) > most:
                out[-1].update(more=len(loose) - most, why=f"only {most} of the {len(loose)} files directly in it")
        for k in sub:
            visit(k, depth + 1)

    tops = list(dict.fromkeys("/" + r.strip("/") for r in roots))
    for r in tops:
        # (a job with a folder and one inside it: planned twice, its second copy "didn't come back" — the first was moved)
        if r in sizes and not any(o != r and o in sizes and _inside(r, o) for o in tops):
            visit(r, 0)
    return out


def parse_env_text(text: str) -> dict[str, str]:
    env = {}
    for line in (text or "").splitlines():
        line = line.strip()
        if not line or line.startswith("#") or "=" not in line:
            continue
        k, v = line.split("=", 1)
        v = v.strip()
        if len(v) > 1 and v[0] == v[-1] and v[0] in "\"'":
            v = v[1:-1]
        env[k.strip().removeprefix("export ").strip()] = v
    return env


def dr_unmap(real: str, maps: list[dict]) -> str:
    """A folder on this computer → where it is in a Backrest snapshot (identity without mappings)."""
    for m in maps or []:
        h = m["host"].rstrip("/")
        if real == h or real.startswith(h + "/"):
            return m["snap"].rstrip("/") + real[len(h):]
    return real


def dr_target(path: str, maps: list[dict]) -> str:
    """A snapshot path → where it lives on the real computer (and in the VM)."""
    return (br_real_path(path, maps) or path) if maps else path


def dr_stack(compose_snap: str, text: str, env_text: str, maps: list[dict]) -> dict:
    real_file = dr_target(compose_snap, maps)
    real_dir = os.path.dirname(real_file)
    env = parse_env_text(env_text)
    st = {"name": os.path.basename(real_dir) or "stack", "dir": real_dir, "file": real_file, "start": True,
          "immich": "immich-server" in (text or ""), "dumps": [], "tools": []}
    if st["immich"]:
        def res(p: str) -> str:
            p = os.path.expanduser(p)
            return os.path.normpath(p if p.startswith("/") else os.path.join(real_dir, p))
        st["upload"] = res(env.get("UPLOAD_LOCATION") or "./library")
        st["dbdata"] = res(env.get("DB_DATA_LOCATION") or "./postgres")
        st["upload_snap"] = dr_unmap(st["upload"], maps)
        st["dbdata_snap"] = dr_unmap(st["dbdata"], maps)
    return st


def dr_restore_bytes(plan: dict) -> int:
    return sum(it["size"] for it in plan.get("items", []) if it["action"] == "restore")


def dr_disk_gb(plan: dict) -> int:
    """The VM's system disk (thin): the system, the images — and, in a light rehearsal, the restored files."""
    if plan.get("mode") == "full":
        return 60
    b = dr_restore_bytes(plan) + sum(it["size"] for it in plan.get("items", []) if it["action"] == "scratch")
    return int(max(40, min(2000, b * 1.6 / 1024 ** 3 + 30)))


def dr_data_gb(plan: dict) -> int:
    """The full restore's data disk (thin): what's restored, plus room for the apps to write."""
    return -(-dr_restore_bytes(plan) * 115 // (100 * 1024 ** 3)) + 10      # rounded up


def dr_space(plan: dict) -> tuple[int, int | None, int, int | None]:
    """(bytes needed where the VM's disks go, free there, bytes needed in the staging folder, free there)."""
    rb = dr_restore_bytes(plan)
    kind, where = plan.get("store_kind") or "dir", plan.get("store") or "/var/lib/libvirt/images/bmdr"
    if kind == "zvol":
        rc, out = _run_quiet(["zfs", "list", "-H", "-p", "-o", "avail", where.split("/")[0]], timeout=20)
        free = int(out.strip()) if rc == 0 and out.strip().isdecimal() else None
    else:
        free = _free_at(where)
    if plan.get("mode") == "full":
        return int(rb * 1.1) + 25 * 1024 ** 3, free, 0, _free_at("/var/tmp")
    if plan.get("mode") == "scratch":
        sb = sum(it["size"] for it in plan.get("items", []) if it["action"] == "scratch")
        return int((rb + sb) * 1.1) + 25 * 1024 ** 3, free, int(rb * 1.05), _free_at("/var/tmp")
    return int(rb * 1.1) + 25 * 1024 ** 3, free, int(rb * 1.05), _free_at("/var/tmp")


def dr_files(plan: dict, py: str, bm: str) -> dict[str, str]:
    """Every file of a rehearsal folder: plain scripts to read, run and delete without backupmanager."""
    vm = "bmdr-" + dr_slug(plan["name"])
    stage = plan["stage"]
    nshares = sum(1 for it in plan.get("items", []) if it["action"] == "share") + \
        sum(1 for s in plan.get("syncs", []) if s.get("share"))
    ram = int(plan.get("ram", 4096))
    user_data = "\n".join([
        "#cloud-config", f"hostname: {vm}", "users:", "  - name: dr", "    sudo: ALL=(ALL) NOPASSWD:ALL",
        "    shell: /bin/bash", "    ssh_authorized_keys:", "      - __PUBKEY__", "ssh_pwauth: false",
        "package_update: true", "packages:"] + [f"  - {p}" for p in (
            "docker.io", "docker-compose-v2", "rsync", "python3", "curl", "iptables")] + [
        "write_files:", "  - path: /etc/backupmanager-rehearsal", "    content: |",
        "      Throw-away disaster-recovery rehearsal VM made by backupmanager. Removed by ./rehearse.sh down.",
        "runcmd:", "  - usermod -aG docker dr", "  - systemctl enable --now docker", ""])
    net_build = (f"<network>\n  <name>bmdr-build</name>\n  <forward mode='nat'/>\n  <bridge name='virbr-bmdrb' stp='on'/>\n"
                 f"  <ip address='{DR_NET_BUILD}.1' netmask='255.255.255.0'>\n    <dhcp>\n"
                 f"      <range start='{DR_NET_BUILD}.100' end='{DR_NET_BUILD}.200'/>\n"
                 f"      <host mac='{DR_MAC}' ip='{DR_NET_BUILD}.10'/>\n    </dhcp>\n  </ip>\n</network>\n")
    net_iso = (f"<network>\n  <!-- no <forward>: only this computer and the VM, no route anywhere else -->\n"
               f"  <name>bmdr-iso</name>\n  <bridge name='virbr-bmdr' stp='on'/>\n  <dns enable='no'/>\n"
               f"  <ip address='{DR_NET_ISO}.1' netmask='255.255.255.0'>\n    <dhcp>\n"
               f"      <range start='{DR_NET_ISO}.100' end='{DR_NET_ISO}.200'/>\n"
               f"      <host mac='{DR_MAC}' ip='{DR_NET_ISO}.10'/>\n    </dhcp>\n  </ip>\n</network>\n")
    sh = r'''#!/usr/bin/env bash
# backupmanager — disaster-recovery rehearsal "@@NAME@@"
# A throw-away VM rebuilt from your backups and cut off from every network except this computer.
#   ./rehearse.sh all      build the VM, restore, start everything, check it, write report.txt
#   ./rehearse.sh ssh      log in to the VM                 ./rehearse.sh report   show the last report
#   ./rehearse.sh down     remove the VM, its disk and the restored files (they hold copies of your passwords)
set -uo pipefail
cd "$(dirname "$(readlink -f "$0")")"
VIRSH="virsh -c qemu:///system"; VXML="virt-xml --connect qemu:///system"
VM=@@VM@@
MAC=@@MAC@@; IP_BUILD=@@NETB@@.10; IP=@@NETI@@.10
STAGE=@@STAGE@@
BM_PY=@@PY@@; BM=@@BM@@
FULL=@@FULL@@     # 1: everything is really restored, onto a data disk of its own
SCRATCH=@@SCRATCH@@  # 1: YOU restore inside the VM, through a read-only gateway (only the repository passwords)
SUDO=sudo; [ "${BM_UNATTENDED:-0}" = 1 ] && SUDO="sudo -n"
@@STORE@@
SSHO=(-i id_dr -o UserKnownHostsFile=known_hosts -o StrictHostKeyChecking=accept-new -o ConnectTimeout=5 -o BatchMode=yes)
T0=$(date +%s)
step() { echo "$(( $(date +%s) - T0 )) $*" >> timings.txt; echo; echo ">>> [$(date +%T)] $*"; }
die() { echo "!!! $*"; echo "$(( $(date +%s) - T0 )) FAILED: $*" >> timings.txt; exit 1; }
vm() { local ip=$1; shift; ssh "${SSHO[@]}" "dr@$ip" "$@"; }
wait_ssh() { for _ in $(seq 1 "${2:-120}"); do vm "$1" true 2>/dev/null && return 0; sleep 5; done; return 1; }
wait_off() {
    for _ in $(seq 1 60); do [ "$(LC_ALL=C $VIRSH domstate "$VM" 2>/dev/null)" = "shut off" ] && return 0; sleep 3; done
    $VIRSH destroy "$VM" >/dev/null 2>&1 || true
}

# (one at a time: a second run removed the first one's VM while it was working)
only_one() {
    exec 9>.lock
    flock -n 9 || { echo "!!! This rehearsal is running already."; exit 75; }
}

# (and one rehearsal at a time on this computer: they share one network address. The monthly one waits for another to end)
others_done() {
    local W=0 OTHER=""
    [ "${BM_UNATTENDED:-0}" = 1 ] && W="${BM_DR_WAIT:-10800}"
    mkdir -p @@LOCKDIR@@ && exec 8>>@@LOCKDIR@@/rehearsal.lock || die "couldn't open the rehearsals' lock file in "@@LOCKDIR@@
    flock -w "$W" 8 || die "another rehearsal is running on this computer. They share one network address, so only one can run at a time - try again when it has ended"
    # (its VM, also when it's off: removed a moment after the run ends, or kept by you to try things)
    W=$(( SECONDS + (W > 600 ? 600 : W) ))
    while :; do
        OTHER=$($VIRSH list --all --name) || die "libvirt doesn't answer (virsh list)"
        OTHER=$(grep '^bmdr-' <<<"$OTHER" | grep -vxF -e "$VM" | tr '\n' ' ')
        [ -n "$OTHER" ] || return 0
        [ "$SECONDS" -lt "$W" ] || break
        sleep "${BM_DR_TICK:-10}"
    done
    die "another rehearsal's VM is still there: ${OTHER% }. They share one network address, so this one can't run beside it. End that one first (🧹 End it on the Recovery rehearsal page, or ./rehearse.sh down in its folder)"
}

down() {
    $VIRSH destroy "$VM" >/dev/null 2>&1 || true
    $VIRSH undefine "$VM" --nvram >/dev/null 2>&1 || $VIRSH undefine "$VM" >/dev/null 2>&1 || true
    gateway_stop
    mountpoint -q "$STAGE/full" 2>/dev/null && $SUDO umount -l "$STAGE/full"
    disk_rm "$VM"; disk_rm "$VM-data"
    # (said only when it's true — what's left (restored files, passwords among them) is named, and the rehearsal's
    # folder is kept so it can be ended again)
    local LEFT="" D
    for D in "$VM" "$VM-data"; do
        if [ "$STORE_KIND" = zvol ]; then $SUDO zfs list "$STORE/$D" >/dev/null 2>&1 && LEFT="$LEFT $STORE/$D"
        else for X in qcow2 img; do $SUDO test -e "$STORE/$D.$X" 2>/dev/null && LEFT="$LEFT $STORE/$D.$X"; done; fi
    done
    "$BM_PY" "$BM" --dr-unstage "$PWD" || LEFT="$LEFT (the restored files in the stage folder)"
    rm -f known_hosts
    if [ -n "$LEFT" ]; then
        echo "⚠️ Not everything could be removed:$LEFT - run 🧹 End it again (it needs your sudo password)."
        return 1
    fi
    echo "The rehearsal VM, its disk and the restored files are gone."
}

build() {
    for t in virsh virt-install virt-xml qemu-img curl ssh scp rsync; do
        command -v "$t" >/dev/null || die "missing: $t (see README.md)"
    done
    VFS=$(command -v virtiofsd || ls /usr/libexec/virtiofsd /usr/lib/virtiofsd /usr/lib/qemu/virtiofsd 2>/dev/null | head -1)
    [ -n "$VFS" ] || [ @@NSHARES@@ = 0 ] || die "virtiofsd is missing (sudo apt install virtiofsd / sudo dnf install virtiofsd) — it shares the big folders read-only"
    [ -f id_dr ] || ssh-keygen -q -t ed25519 -N "" -C "backupmanager-rehearsal" -f id_dr
    for n in bmdr-build bmdr-iso; do
        $VIRSH net-info "$n" >/dev/null 2>&1 || { $VIRSH net-define "$n.xml" >/dev/null && $VIRSH net-autostart "$n" >/dev/null; }
        $VIRSH net-start "$n" >/dev/null 2>&1 || true
    done
    store_prep || die "couldn't prepare $STORE for the VM's disks"
    BASE="$IMGDIR/base-ubuntu.img"
    if ! $SUDO test -f "$BASE"; then
        echo "Downloading Ubuntu 24.04 (once)..."
        # (checked against the SHA256SUMS published next to it before it's used)
        IMGURL="@@IMGURL@@"
        WANT=$(curl -fsSL "${IMGURL%/*}/SHA256SUMS" | awk -v f="${IMGURL##*/}" '$2 == f || $2 == "*" f {print $1}')
        [[ "$WANT" =~ ^[0-9a-f]{64}$ ]] || die "couldn't read the image's published checksum"
        $SUDO curl -fL -o "$BASE.part" "$IMGURL" || die "the download failed"
        echo "$WANT  $BASE.part" | $SUDO sha256sum -c - >/dev/null || { $SUDO rm -f "$BASE.part"; die "the download doesn't match its published checksum"; }
        $SUDO mv "$BASE.part" "$BASE" || die "the download failed"
    fi
    disk_root "$VM" @@DISK@@ "$BASE" || die "couldn't make the VM's disk in $STORE"
    sed "s|__PUBKEY__|$(cat id_dr.pub)|" user-data.yaml > "/tmp/$VM.yaml"
    virt-install --connect qemu:///system --name "$VM" --memory @@RAM@@ --vcpus @@CPUS@@ --import \
        --disk "path=$(disk_path "$VM"),bus=virtio,$(disk_opts)" --network "network=bmdr-build,mac=$MAC" --osinfo ubuntu24.04 \
        --memorybacking source.type=memfd,access.mode=shared \
        --cloud-init "user-data=/tmp/$VM.yaml" --graphics none --noautoconsole >/dev/null || die "virt-install failed"
    rm -f "/tmp/$VM.yaml"
    wait_ssh "$IP_BUILD" 180 || die "the VM didn't come up"
    vm "$IP_BUILD" "cloud-init status --wait >/dev/null 2>&1; docker compose version" >/dev/null || die "Docker didn't install in the VM"
}

datadisk_up() {   # full restore: a disk of its own, restored into here on this computer, then handed to the VM
    mkdir -p "$STAGE"; chmod 700 "$STAGE"
    disk_rm "$VM-data"
    disk_data "$VM-data" @@DATAGB@@ raw || die "couldn't make the data disk in $STORE"
    DEV=$(disk_path "$VM-data" img)
    $SUDO mkfs.ext4 -q -F -L bmdrdata -m 0 "$DEV" || die "couldn't format the data disk"
    $SUDO mkdir -p "$STAGE/full" && $SUDO mount -o noatime "$DEV" "$STAGE/full" || die "couldn't mount the data disk"
    $SUDO chown "$(id -u):$(id -g)" "$STAGE/full"
    echo "  data disk: $DEV (@@DATAGB@@ GB, thin) — mounted at $STAGE/full"
}

datadisk_down() { sync; $SUDO umount "$STAGE/full" || die "couldn't unmount the data disk (is something using $STAGE/full?)"; }

copyin() {
    vm "$IP_BUILD" "sudo mkdir -p /dr/restore && sudo chown dr /dr" || die "the VM can't be reached"
    R=(rsync); [ -f "$STAGE/.root" ] && R=($SUDO rsync)
    if [ "$FULL" = 1 ]; then    # the data stays on its own disk — only the compose files go in now (for the images)
        "${R[@]}" -a --numeric-ids --files-from="$STAGE/full/min-files.txt" --rsync-path="sudo rsync" -e "ssh ${SSHO[*]}" \
            "$STAGE/full/tree/" "dr@$IP_BUILD:/dr/restore/" || die "copying the compose files into the VM failed"
    elif [ -d "$STAGE/tree" ]; then
        "${R[@]}" -a --numeric-ids --rsync-path="sudo rsync" -e "ssh ${SSHO[*]}" "$STAGE/tree/" "dr@$IP_BUILD:/dr/restore/" \
            || die "copying the restored files into the VM failed"
    fi
    if [ "$SCRATCH" = 1 ]; then   # only to know the container images — removed again before your turn
        [ -d "$STAGE/hint" ] && "${R[@]}" -a --rsync-path="sudo rsync" -e "ssh ${SSHO[*]}" "$STAGE/hint/" "dr@$IP_BUILD:/dr/hint/"
        RB=$(command -v restic) || die "restic isn't installed here (the VM gets the same restic as this computer)"
        scp -q "${SSHO[@]}" "$RB" "dr@$IP_BUILD:/tmp/restic" && vm "$IP_BUILD" "sudo install -m 755 /tmp/restic /usr/local/bin/restic" \
            || die "couldn't put restic into the VM"
    fi
    scp -q "${SSHO[@]}" plan.json dr-inside.py "$STAGE/shares.json" "dr@$IP_BUILD:/dr/" || die "copying the plan failed"
    vm "$IP_BUILD" "sudo python3 /dr/dr-inside.py place" || die "placing the files failed"
}

images() {
    ROOTV=""; [ "$SCRATCH" = 1 ] && ROOTV="DR_ROOT=/dr/hint"
    IMGS=$(vm "$IP_BUILD" "sudo env $ROOTV python3 /dr/dr-inside.py images") || die "reading the compose files failed"
    : > images.txt
    for i in $IMGS; do
        if [[ "$i" == "!"* ]]; then
            echo "  the images of ${i#!}: unknown — docker compose can't read its files (see above)"
            echo "missing the images of ${i#!} (docker compose can't read its files)" >> images.txt; continue
        fi
        if docker image inspect "$i" >/dev/null 2>&1 && docker save "$i" | vm "$IP_BUILD" "sudo docker load -q" >/dev/null; then
            echo "  $i — copied from this computer (the version you run)"; echo "host $i" >> images.txt; continue
        fi
        if vm "$IP_BUILD" "sudo docker pull -q $(printf %q "$i")" >/dev/null; then
            echo "  $i — downloaded (this computer doesn't have it)"; echo "pulled $i" >> images.txt
        else
            echo "  $i — MISSING"; echo "missing $i" >> images.txt
        fi
    done
    [ "$SCRATCH" = 1 ] && vm "$IP_BUILD" "sudo rm -rf /dr/hint"
    return 0
}

gateway_start() {   # read-only gateway to your real repositories + an ssh tunnel that brings it into the VM
    rm -f gateway.json gateway-stats.json
    G=("$BM_PY" "$BM" --dr-gateway "$PWD")
    # (as you, never through sudo: root's own settings are empty, and nothing was served)
    "${G[@]}" > gateway.log 2>&1 8>&- 9>&- & echo $! > gateway.pid
    for _ in $(seq 1 30); do [ -s gateway.json ] && break; sleep 1; done
    [ -s gateway.json ] || die "the read-only gateway didn't start (see gateway.log)"
    FW=$(python3 -c 'import json,sys; print(" ".join("-R %d:127.0.0.1:%d" % (v["vm_port"], v["host_port"]) for v in json.load(open(sys.argv[1])).values()))' gateway.json)
    # shellcheck disable=SC2086
    ssh "${SSHO[@]}" -N -o ExitOnForwardFailure=yes -o ServerAliveInterval=30 $FW "dr@$IP" 8>&- 9>&- & echo $! > tunnel.pid
    sleep 2
}

gateway_stop() {
    local P
    for f in tunnel.pid gateway.pid; do
        [ -f "$f" ] || continue
        P=$(cat "$f")      # (after a restart that number can be another program's: only ours is stopped)
        if [[ "$P" =~ ^[0-9]+$ ]] && tr '\0' ' ' < "/proc/$P/cmdline" 2>/dev/null | grep -qF -e "--dr-gateway $PWD" -e "-i id_dr "; then
            kill "$P" 2>/dev/null
        fi
        rm -f "$f"
    done
    return 0
}

your_turn() {
    vm "$IP" "sudo python3 /dr/dr-inside.py prepare" || die "the VM isn't cut off — stopped before your turn"
    if [ -t 0 ] && [ "${BM_UNATTENDED:-0}" != 1 ]; then
        echo
        echo "=================================================================================================="
        echo " YOUR TURN: you're logged in to the rehearsal VM. Restore with:   sudo dr-restore"
        echo " (it asks for each repository's password). The guide: cat /dr/RESTORE-GUIDE.txt"
        echo " Log out (exit) when you're done — then everything is started and checked."
        echo "=================================================================================================="
        ssh -t "${SSHO[@]}" "dr@$IP"
    else
        echo "Unattended: the from-scratch restore needs you — skipped."
    fi
}

isolate() {
    vm "$IP_BUILD" "sudo poweroff" >/dev/null 2>&1; wait_off
    $VXML "$VM" --edit --network "network=bmdr-iso,mac=$MAC" >/dev/null || die "couldn't move the VM to the cut-off network"
    $VXML "$VM" --remove-device --filesystem all >/dev/null 2>&1 || true
    while read -r tag dir; do
        [ -n "$tag" ] || continue
        $VXML "$VM" --add-device --filesystem "type=mount,accessmode=passthrough,driver.type=virtiofs,source.dir=$dir,target.dir=$tag" \
            >/dev/null || echo "  couldn't share $dir"
    done < <(python3 -c 'import json,sys; [print(s["tag"], s["dir"]) for s in json.load(open(sys.argv[1]))]' "$STAGE/shares.json")
    if [ "$FULL" = 1 ]; then
        $VXML "$VM" --add-device --disk "path=$(disk_path "$VM-data" img),bus=virtio,serial=bmdrdata,$(disk_opts raw)" \
            >/dev/null || die "couldn't give the VM its data disk"
    fi
    $VIRSH start "$VM" >/dev/null || die "the VM didn't start on the cut-off network"
    wait_ssh "$IP" 120 || die "the VM doesn't answer on the cut-off network"
}

run_inside() {
    vm "$IP" "sudo python3 /dr/dr-inside.py run"; local rc=$?
    scp -q "${SSHO[@]}" "dr@$IP:/dr/report.json" report.json || die "no report came back from the VM"
    return $rc
}

case "${1:-all}" in
    all)
        only_one
        rm -f timings.txt report.json report.txt images.txt
        others_done
        if $VIRSH dominfo "$VM" >/dev/null 2>&1; then echo "An earlier rehearsal VM is still there — removing it first."; down; fi
        step "build the VM (Ubuntu + Docker — it reaches the internet only now, before anything of yours is in it)"; build
        if [ "$FULL" = 1 ]; then step "make the data disk for the full restore"; datadisk_up; fi
        step "restore from your backups on this computer (read-only: nothing in the backups changes)"
        "$BM_PY" "$BM" --dr-stage "$PWD" || die "restoring from the backup failed"
        step "copy the restored files into the VM"; copyin
        step "container images"; images
        if [ "$FULL" = 1 ]; then datadisk_down; fi
        step "cut the VM off from every network but this computer; share the big folders read-only"; isolate
        if [ "$SCRATCH" = 1 ]; then
            step "open the read-only gateway to your repositories"; gateway_start
            step "your turn: restore from scratch in the VM"; your_turn
        fi
        step "start everything, load the databases, check"; run_inside
        step "done"
        "$BM_PY" "$BM" --dr-report "$PWD" ;;
    down) down ;;
    ssh) [ "$SCRATCH" = 1 ] && [ ! -f tunnel.pid ] && gateway_start
         ssh -t "${SSHO[@]}" "dr@$IP" ;;
    check) step "start everything, load the databases, check (again)"; run_inside; "$BM_PY" "$BM" --dr-report "$PWD" ;;
    report) "$BM_PY" "$BM" --dr-report "$PWD" ;;
    *) echo "usage: ./rehearse.sh all|ssh|check|report|down"; exit 1 ;;
esac
'''
    q = shlex.quote
    sh = (sh.replace("@@STORE@@", vm_store_sh(plan.get("store_kind") or "dir",
                                                plan.get("store") or "/var/lib/libvirt/images/bmdr"))
          .replace("@@FULL@@", "1" if plan.get("mode") == "full" else "0")
          .replace("@@SCRATCH@@", "1" if plan.get("mode") == "scratch" else "0")
          .replace("@@DATAGB@@", str(dr_data_gb(plan)))
          .replace("@@NAME@@", plan["name"].replace('"', "'")).replace("@@VM@@", vm).replace("@@MAC@@", DR_MAC)
          .replace("@@NETB@@", DR_NET_BUILD).replace("@@NETI@@", DR_NET_ISO).replace("@@STAGE@@", q(stage))
          .replace("@@PY@@", q(py)).replace("@@BM@@", q(bm)).replace("@@NSHARES@@", str(nshares))
          .replace("@@LOCKDIR@@", q(str(CONFIG_DIR)))
          .replace("@@IMGURL@@", DR_IMAGE_URL).replace("@@DISK@@", str(dr_disk_gb(plan)))
          .replace("@@RAM@@", str(ram)).replace("@@CPUS@@", str(int(plan.get("cpus", 2)))))
    readme = f"""# Disaster-recovery rehearsal: {plan['name']}

Made by backupmanager. Everything here is a plain script you can read, run and delete.

    ./rehearse.sh all      build the VM, restore, start everything, check it → report.txt
    ./rehearse.sh ssh      log in to the VM (user dr)
    ./rehearse.sh down     remove the VM, its disk and the restored files

What happens:
1. A throw-away Ubuntu VM ({vm}) with Docker is built. Only now, before anything of yours is in it, can it reach
   the internet (to install Docker).
2. On this computer, the chosen folders are restored from your backups into {stage}; the big ones are opened
   read-only straight from the backup (restic / borg / kopia mount), or from a sync job's copy.
3. The restored files go into the VM; container images are copied from this computer (the versions you run).
4. The VM is moved to a network with no route anywhere (bmdr-iso: only this computer can reach it) and the big
   folders appear in it read-only (virtiofs). Apps that write next to them write into a throw-away layer.
5. Inside: the network is checked to be cut off, every restored backup job / sync / timer is switched off, the
   stacks start, database dumps are loaded into fresh databases, and everything is checked.

Needs: libvirt / KVM (virsh, virt-install, virt-xml), qemu-img, virtiofsd (for shared folders), rsync, sudo.
Open an app from your desktop: ssh -L PORT:{DR_NET_ISO}.10:PORT you@this-computer  →  http://localhost:PORT
The VM and {stage} hold copies of your data and passwords: ./rehearse.sh down when you're done.
"""
    return {"rehearse.sh": sh, "user-data.yaml": user_data, "bmdr-build.xml": net_build, "bmdr-iso.xml": net_iso,
            "dr-inside.py": DR_INSIDE_PY, "README.md": readme, "plan.json": json.dumps(plan, indent=1)}


# --- 🔑 restore from scratch: a READ-ONLY gateway to your real repositories (your logins stay on this computer) ---
DR_VM_PORT = 8900      # in the VM: rest:http://127.0.0.1:8900+N/ (an ssh tunnel from this computer)



# Moving one restored item into the rehearsal's tree (as root when the stage is root's): each end is entered with
# cd -P and checked to really be inside its folder, then held open — the move goes by the held folders, so a link
# swapped in afterwards can't aim it elsewhere (no check-then-act window). Never into an existing folder (-T).
DR_MOVE_BASH = r"""
inside() { case "$1/" in "$2"/*) return 0 ;; esac; return 1; }
cd -P -- "$1" 2>/dev/null && inside "$(pwd -P)" "$3" || exit 3
exec 3<. || exit 3
cd -P -- "$4" 2>/dev/null && inside "$(pwd -P)" "$6" || exit 3
[ -L "/proc/self/fd/3/$2" ] && exit 3
exec mv -T -- "./$5" "/proc/self/fd/3/$2"
"""

def dr_rclone_target(repo: str, env: dict) -> tuple[str | None, dict, str | None]:
    """A restic repository → (what `rclone serve restic` should serve, rclone's environment, or a REST URL).
    The cloud keys come from the job's own settings and only ever go to rclone on this computer."""
    e: dict[str, str] = {}
    if repo.startswith("rclone:"):
        return repo[7:], e, None
    if repo.startswith("/"):
        return repo, e, None
    if repo.startswith("rest:"):
        return None, e, repo[5:]
    if repo.startswith("sftp:"):
        m = re.match(r"^sftp://(?:([^@/]+)@)?([^:/]+)(?::(\d+))?/(.*)$", repo) or \
            re.match(r"^sftp:(?:([^@:]+)@)?([^:]+):()(.*)$", repo)
        if not m:
            return None, e, None
        user, host, port, path = m.groups()
        ssh = "ssh -o BatchMode=yes" + (f" -p {port}" if port else "") + f" {(user + '@') if user else ''}{host}"
        return f":sftp,ssh='{ssh}':{path}", e, None
    if repo.startswith("s3:"):
        rest = repo[3:]
        m = re.match(r"^(https?://[^/]+)/(.+)$", rest) or re.match(r"^([^/]+)/(.+)$", rest)
        if not m:
            return None, e, None
        ep, path = m.groups()
        if not ep.startswith("http"):
            ep = "https://" + ep
        e.update({"RCLONE_S3_ACCESS_KEY_ID": env.get("AWS_ACCESS_KEY_ID", ""),
                  "RCLONE_S3_SECRET_ACCESS_KEY": env.get("AWS_SECRET_ACCESS_KEY", "")})
        if env.get("AWS_DEFAULT_REGION"):
            e["RCLONE_S3_REGION"] = env["AWS_DEFAULT_REGION"]
        prov = "AWS" if "amazonaws.com" in ep else "Other"
        return f":s3,provider={prov},endpoint='{ep}':{path}", e, None
    if repo.startswith("b2:"):
        bucket, _x, path = repo[3:].partition(":")
        e.update({"RCLONE_B2_ACCOUNT": env.get("B2_ACCOUNT_ID", ""), "RCLONE_B2_KEY": env.get("B2_ACCOUNT_KEY", "")})
        return f":b2:{bucket}/{path.lstrip('/')}", e, None
    if repo.startswith("azure:"):
        cont, _x, path = repo[6:].partition(":")
        e.update({"RCLONE_AZUREBLOB_ACCOUNT": env.get("AZURE_ACCOUNT_NAME", ""),
                  "RCLONE_AZUREBLOB_KEY": env.get("AZURE_ACCOUNT_KEY", "")})
        return f":azureblob:{cont}/{path.lstrip('/')}", e, None
    if repo.startswith("gs:"):
        bucket, _x, path = repo[3:].partition(":")
        e.update({"RCLONE_GCS_SERVICE_ACCOUNT_FILE": env.get("GOOGLE_APPLICATION_CREDENTIALS", ""),
                  "RCLONE_GCS_PROJECT_NUMBER": env.get("GOOGLE_PROJECT_ID", "")})
        return f":gcs:{bucket}/{path.lstrip('/')}", e, None
    return None, e, None


def dr_readonly_proxy(listen_port: int, upstream: str, stats: dict, auth: str = ""):
    """An HTTP proxy that only lets reads through (GET / HEAD): anything that would add, change or delete is refused."""
    import http.client
    import urllib.parse
    from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
    u = urllib.parse.urlparse(upstream)
    base = u.path.rstrip("/")

    class H(BaseHTTPRequestHandler):
        protocol_version = "HTTP/1.1"

        def log_message(self, *_a) -> None:
            pass

        def _refuse(self) -> None:
            stats["refused"] = stats.get("refused", 0) + 1
            n = self.headers.get("Content-Length")
            if n and n.isdecimal():
                self.rfile.read(min(int(n), 1 << 20))
            body = b"read-only gateway: changing the repository isn't allowed in a rehearsal\n"
            self.send_response(403)
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)

        do_POST = do_PUT = do_DELETE = do_PATCH = _refuse  # noqa: N815

        def _pass(self) -> None:
            conn = (http.client.HTTPSConnection if u.scheme == "https" else http.client.HTTPConnection)(
                u.hostname, u.port, timeout=600)
            hdr = {k: v for k, v in self.headers.items() if k.lower() in ("accept", "range", "if-none-match")}
            if auth:
                hdr["Authorization"] = auth
            try:
                conn.request(self.command, base + self.path, headers=hdr)
                r = conn.getresponse()
            except OSError as e:
                body = f"upstream: {e}\n".encode()
                self.send_response(502)
                self.send_header("Content-Length", str(len(body)))
                self.end_headers()
                self.wfile.write(body)
                return
            stats["requests"] = stats.get("requests", 0) + 1
            whole = None
            if r.getheader("Content-Length") is None and self.command == "GET":
                whole = r.read()          # e.g. a chunked listing: pass it on with its length
            self.send_response(r.status)
            for k, v in r.getheaders():
                if k.lower() in ("content-type", "content-length", "content-range", "accept-ranges", "etag"):
                    self.send_header(k, v)
            if whole is not None:
                self.send_header("Content-Length", str(len(whole)))
            self.end_headers()
            if self.command == "HEAD":
                r.read()
                return
            if whole is not None:
                self.wfile.write(whole)
                stats["bytes"] = stats.get("bytes", 0) + len(whole)
                return
            while True:
                chunk = r.read(1 << 16)
                if not chunk:
                    break
                self.wfile.write(chunk)
                stats["bytes"] = stats.get("bytes", 0) + len(chunk)

        do_GET = do_HEAD = _pass  # noqa: N815

    return ThreadingHTTPServer(("127.0.0.1", listen_port), H)


def dr_free_port(start: int, used: set) -> int:
    lp = listening_ports()
    p = start
    while p in lp or p in used:
        p += 1
    used.add(p)
    return p


def run_dr_gateway(folder: Path) -> int:
    """For the rehearsal's from-scratch sources: rclone serves each repository (append-only) on this computer's
    localhost, and a read-only proxy in front of it is what the VM reaches (through an ssh tunnel)."""
    plan = json.loads((folder / "plan.json").read_text())
    state = load_state()
    procs, servers, out, used = [], [], {}, set()
    stats: dict[str, dict] = {}
    for si, src in enumerate(plan["sources"]):
        if not any(it.get("src") == si and it["action"] == "scratch" for it in plan["items"]):
            continue
        ctx = dr_ctx(state, src)
        st = stats.setdefault(str(si), {"label": src["label"]})
        if not ctx or ctx["kind"] != "restic":
            st["error"] = "only restic repositories can be reached from the VM"
            continue
        repo = ctx.get("repo_id") or (ctx.get("env") or {}).get("RESTIC_REPOSITORY") or ctx["repo"]   # (with its login)
        target, renv, url = dr_rclone_target(repo, {**os.environ, **(ctx.get("env") or {})})
        auth = ""
        if url:
            pu = __import__("urllib.parse").parse.urlparse(url)
            if pu.username:
                import base64
                auth = "Basic " + base64.b64encode(f"{pu.username}:{pu.password or ''}".encode()).decode()
                url = url.replace(f"{pu.username}:{pu.password}@" if pu.password else f"{pu.username}@", "", 1)
            upstream = url
        elif target:
            if not shutil.which("rclone"):
                st["error"] = "rclone isn't installed here (it serves the repository to the gateway)"
                continue
            rp = dr_free_port(19000 + si, used)
            env = {**os.environ, **(ctx.get("env") or {}), **renv}
            procs.append(subprocess.Popen(["rclone", "serve", "restic", target, "--addr", f"127.0.0.1:{rp}",
                                           "--append-only", "--log-level", "ERROR"], env=env,
                                          stdout=subprocess.DEVNULL, stderr=open(folder / f"gateway-rclone{si}.log", "w")))
            upstream = f"http://127.0.0.1:{rp}/"
        else:
            st["error"] = f"this kind of repository can't be served to the VM ({ctx['repo'].split(':')[0]}:)"
            continue
        gp = dr_free_port(18900 + si, used)
        srv = dr_readonly_proxy(gp, upstream, st, auth)
        threading.Thread(target=srv.serve_forever, daemon=True).start()
        servers.append(srv)
        out[str(si)] = {"host_port": gp, "vm_port": DR_VM_PORT + si}
        st["served"] = True
    (folder / "gateway.json").write_text(json.dumps(out))
    print(f"read-only gateway: {len(out)} repositor{'y' if len(out) == 1 else 'ies'}", flush=True)
    stop = threading.Event()
    signal.signal(signal.SIGTERM, lambda *_a: stop.set())
    signal.signal(signal.SIGINT, lambda *_a: stop.set())
    while not stop.wait(5):
        with contextlib.suppress(OSError):
            (folder / "gateway-stats.json").write_text(json.dumps(stats))
    with contextlib.suppress(OSError):
        (folder / "gateway-stats.json").write_text(json.dumps(stats))
    for srv in servers:
        srv.shutdown()
    for pr in procs:
        pr.terminate()
    return 0


def _dr_sudo() -> list[str]:
    return ["sudo", "-n"] if os.environ.get("BM_UNATTENDED") == "1" else ["sudo"]


def dr_compose_refs(text: str) -> list[str]:
    """The files a compose file can't be read without: what it names under env_file, include and extends."""
    out: list[str] = []

    def add(v: str) -> None:
        v = re.sub(r"\s+#.*$", "", v.strip()).strip()
        for x in v.strip("[]").split(",") if v.startswith("[") else [v]:
            x = re.sub(r"^\{?\s*(?:path|file)\s*:\s*", "", x.strip()).strip("{} ").strip("\"'")
            if x and "$" not in x and "://" not in x and not re.match(r"[\w-]+\s*:(\s|$)", x) and x not in out:
                out.append(x)
    key, depth = "", -1
    for line in text.splitlines():
        if not line.strip() or line.lstrip().startswith("#"):
            continue
        ind = len(line) - len(line.lstrip())
        if key and (ind > depth or (ind == depth and line.lstrip().startswith("-"))):
            m = re.match(r"\s*(?:-\s*)?(path|file|env_file)\s*:\s*(.+)$", line)
            if m:
                add(m.group(2))
            elif key != "extends" and re.match(r"\s*-\s+", line):
                add(re.sub(r"^\s*-\s+", "", line))
            continue
        key = ""
        m = re.match(r"\s*(env_file|include|extends)\s*:\s*(.*)$", line)
        if m and re.sub(r"#.*$", "", m.group(2)).strip():
            rest = m.group(2).strip()
            if m.group(1) != "extends":
                add(rest)
            elif f := re.search(r"\bfile\s*:\s*([^,}]+)", rest):
                add(f.group(1))
        elif m:
            key, depth = m.group(1), ind
    return out


def dr_compose_files(st: dict, read) -> list[tuple[str, str]]:
    """[(path, text)] of everything docker compose reads for one stack: its file, its .env, and the files those name.
    read(path) → its text, or None (not in the backup)."""
    out: dict[str, str] = {}
    todo, seen = [st["file"], st["dir"] + "/.env"], set()
    while todo and len(seen) < 60:
        f = os.path.normpath(todo.pop(0))
        if f in seen:
            continue
        seen.add(f)
        text = read(f)
        if text is None or len(text) > 1 << 20:
            continue
        out[f] = text
        if f.endswith((".yml", ".yaml")):
            here = os.path.dirname(f)
            todo += [os.path.join(here, x) for x in dr_compose_refs(text)] + [here + "/.env"]
    return list(out.items())


def dr_stage(folder: Path) -> int:
    """On this computer: restore the chosen folders, open the big ones read-only, list what the VM shares."""
    plan = json.loads((folder / "plan.json").read_text())
    state = load_state()
    stage = Path(plan["stage"])
    full = plan.get("mode") == "full"
    work = stage / "full" if full else stage        # full: on the data disk rehearse.sh mounted there
    if full and not os.path.ismount(work):
        print(f"The data disk isn't mounted at {work}.")
        return 1
    restore, tree, mnt = work / "restore", work / "tree", stage / "mnt"
    stage.mkdir(parents=True, exist_ok=True)
    for d in (restore, tree, mnt):
        d.mkdir(parents=True, exist_ok=True)
    os.chmod(stage, 0o700)
    shares, notes, rc_all, tagn = [], [], 0, 0

    def there(p: Path) -> bool:
        # (restored by root with its own permissions: perhaps in a folder you can't look into)
        try:
            os.lstat(p)
            return True
        except (FileNotFoundError, NotADirectoryError):
            return False
        except OSError:
            return (stage / ".root").exists() and \
                subprocess.run(_dr_sudo() + ["test", "-e", str(p), "-o", "-L", str(p)]).returncode == 0
    for si, src in enumerate(plan["sources"]):
        ctx = dr_ctx(state, src)
        if not ctx:
            notes.append(f"❌ {src['label']}: that job doesn't exist any more")
            rc_all = 1
            continue
        items = [it for it in plan["items"] if it.get("src") == si]
        rest = [it for it in items if it["action"] == "restore"]
        if plan.get("mode") == "scratch" and ctx["kind"] == "restic":
            def hint(f: str, ctx=ctx, items=items, src=src) -> str | None:
                sp = dr_unmap(f, ctx.get("maps") or [])
                if any(it["action"] == "scratch" and (sp == it["path"] or sp.startswith(it["path"].rstrip("/") + "/"))
                       for it in items):
                    return dr_read(ctx, {"id": src["snap_id"]}, sp)
                return None
            for st in plan.get("stacks") or []:
                for real, txt in dr_compose_files(st, hint):
                    hp = stage / "hint" / real.lstrip("/")
                    hp.parent.mkdir(parents=True, exist_ok=True)
                    hp.write_text(txt)
        print(f"\n— {src['label']}: restoring {len(rest)} folder(s) from {src.get('time', '')[:16]}", flush=True)
        incl = []
        for it in rest:
            incl += it.get("files_only") or [it["path"]]
        if incl and ctx["kind"] == "restic":
            if ctx.get("sudo"):
                (stage / ".root").write_text("1")
            fd, lst = tempfile.mkstemp(prefix="bmdr-incl-")
            with os.fdopen(fd, "w") as fh:
                fh.write("\n".join(restic_include_line(p) for p in incl) + "\n")
            os.chmod(lst, 0o644)
            cmd = restic_ctx_cmd(ctx, "--no-lock", "restore", src["snap_id"], "--target", str(restore), "--include-file",
                                 lst) if restic_version() >= (0, 17, 0) else \
                restic_ctx_cmd(ctx, "--no-lock", "restore", src["snap_id"], "--target", str(restore),
                               *[a for p in incl for a in ("--include", restic_literal(p))])
            if ctx.get("sudo"):
                cmd = _dr_sudo() + cmd[2:]      # interactive: sudo may ask for your password
            r = subprocess.run(cmd)
            os.unlink(lst)
            if r.returncode:
                notes.append(f"⚠️ {src['label']}: restic restore ended with code {r.returncode}")
                rc_all = rc_all or (0 if r.returncode == 3 else 1)
        elif incl and ctx["kind"] == "borg":
            r = subprocess.run(["borg", "extract", "--bypass-lock", f"::{src['snap_id']}", *[p.lstrip("/") for p in incl]],
                               cwd=restore, env=_ctx_env(ctx))
            if r.returncode:
                notes.append(f"⚠️ {src['label']}: borg extract ended with code {r.returncode}")
                rc_all = 1
        elif incl:
            base = (src.get("paths") or ["/"])[0].rstrip("/")
            for p in incl:
                dst = restore / p.lstrip("/")
                dst.parent.mkdir(parents=True, exist_ok=True)
                r = subprocess.run(["kopia", "restore", src["snap_id"] + p[len(base):], str(dst)], env=_ctx_env(ctx))
                if r.returncode:
                    notes.append(f"⚠️ {src['label']}: kopia couldn't restore {p}")
                    rc_all = 1
        maps = ctx.get("maps") or []
        gone = []
        for it in items:
            if it.get("more") and it["action"] in ("restore", "scratch"):
                notes.append(f"⚠️ {it['path']}: {it['more']} more files lie directly in it than a rehearsal can name one by one — "
                             "those were left out here (they are in the backup)")
        for it in rest:
            for p in it.get("files_only") or [it["path"]]:
                got = restore / p.lstrip("/")
                dest = tree / dr_target(p, maps).lstrip("/")
                if not there(got):
                    gone.append(p)
                else:
                    dest.parent.mkdir(parents=True, exist_ok=True)
                    try:
                        os.replace(got, dest)
                    except OSError:
                        rc = subprocess.run((["sudo", "-n"] if (stage / ".root").exists() else []) +
                                            ["bash", "-c", DR_MOVE_BASH, "dr-move", str(dest.parent), dest.name,
                                             os.path.realpath(tree), str(got.parent), got.name,
                                             os.path.realpath(restore)]).returncode
                        if rc:
                            notes.append(f"⚠️ {p}: not moved — " + (
                                "a link on the way leads out of the rehearsal's folder" if rc == 3 else
                                f"the move failed (code {rc}: a folder already there, or sudo needs a password)"))
        if gone:      # (whatever the tool said: it ends well when a name matched nothing)
            notes.append((f"⚠️ {src['label']}: {len(gone)} of {len(incl)} didn't come back from the backup: " + ", ".join(gone[:3]) +
                          (" …" if len(gone) > 3 else "")).encode("utf-8", "replace").decode())
        big = [it for it in items if it["action"] == "share"]
        if big:
            mp = mnt / f"src{si}"
            mp.mkdir(exist_ok=True)
            base = None
            if ctx["kind"] == "restic":
                cmd = restic_ctx_cmd(ctx, "--no-lock", "mount", "--allow-other", str(mp))
                if ctx.get("sudo"):
                    cmd = _dr_sudo() + cmd[2:]
                p = subprocess.Popen(cmd, stdout=subprocess.DEVNULL, stderr=open(stage / f"mount{si}.log", "w"),
                                     start_new_session=True)
                (stage / f"mount{si}.pid").write_text(str(p.pid))
                base = mp / "ids" / src["short_id"]
            elif ctx["kind"] == "borg":
                subprocess.run(["borg", "mount", "-o", "allow_other,ro", f"::{src['snap_id']}", str(mp)], env=_ctx_env(ctx))
                base = mp
            else:
                p = subprocess.Popen(["kopia", "mount", src["snap_id"], str(mp), "--fuse-allow-other"], env=_ctx_env(ctx),
                                     stdout=subprocess.DEVNULL, stderr=open(stage / f"mount{si}.log", "w"),
                                     start_new_session=True)
                (stage / f"mount{si}.pid").write_text(str(p.pid))
                base = mp
            for _ in range(60):
                if base.exists() if not ctx.get("sudo") else subprocess.run(["sudo", "-n", "test", "-d", str(base)]).returncode == 0:
                    break
                time.sleep(1)
            kbase = (src.get("paths") or ["/"])[0].rstrip("/") if ctx["kind"] == "kopia" else ""
            for it in big:
                d = str(base) + (it["path"][len(kbase):] if kbase else it["path"])
                shares.append({"tag": f"bmdr{tagn}", "dir": d, "target": dr_target(it["path"], maps),
                               "overlay": it.get("overlay", True), "kind": "backup", "label": src["label"]})
                tagn += 1
    for sy in plan.get("syncs") or []:
        if not sy.get("share"):
            continue
        mp = mnt / f"sync{tagn}"
        mp.mkdir(exist_ok=True)
        dest = sy["dest"]
        if dest.startswith("/") or dest.startswith("~"):
            dest = os.path.expanduser(dest)
            bound = subprocess.run(_dr_sudo() + ["mount", "--bind", dest, str(mp)]).returncode == 0
            ok = bound and subprocess.run(_dr_sudo() + ["mount", "-o", "remount,bind,ro", str(mp)]).returncode == 0
            if bound and not ok:   # (never left WRITABLE: the real copy would be inside the folder deleted at the end)
                subprocess.run(_dr_sudo() + ["umount", str(mp)])
        else:
            ok = subprocess.run(["rclone", "mount", dest, str(mp), "--read-only", "--allow-other", "--daemon",
                                 "--vfs-cache-mode", "off"]).returncode == 0
        if not ok:
            notes.append(f"⚠️ {sy['name']}: its copy ({sy['dest']}) couldn't be opened read-only")
            continue
        shares.append({"tag": f"bmdr{tagn}", "dir": str(mp), "target": sy["source"], "overlay": True, "kind": "sync",
                       "label": sy["name"]})
        tagn += 1
    for hf in plan.get("host_files") or []:
        for f in hf["files"]:
            if os.path.exists(f):
                dest = tree / f.lstrip("/")
                try:
                    dest.parent.mkdir(parents=True, exist_ok=True)
                    shutil.copy2(f, dest)
                except OSError as e:
                    notes.append(f"⚠️ {hf['name']}: {f} couldn't be copied ({e.strerror or e}) - this stack is started without it")
        notes.append(f"⚠️ {hf['name']}: its compose file isn't in your backups — taken from this computer for the "
                     "rehearsal (in a real disaster it would be gone)")
    if full:   # what goes into the VM before the data disk does: the compose files (to know the images)
        def restored(f: str) -> str | None:
            p = tree / f.lstrip("/")
            try:
                if os.stat(p).st_size > 1 << 20:
                    return None
                return p.read_text(errors="replace")
            except (FileNotFoundError, NotADirectoryError, IsADirectoryError):
                return None
            except OSError:      # (root's: it was restored with its own permissions)
                r = subprocess.run(_dr_sudo() + ["head", "-c", "1048577", "--", str(p)], capture_output=True, text=True,
                                   errors="replace") if (stage / ".root").exists() else None
                return r.stdout if r and r.returncode == 0 else None
        mins = [f.lstrip("/") for st in plan.get("stacks") or [] for f, _t in dr_compose_files(st, restored)]
        (work / "min-files.txt").write_text("\n".join(mins) + "\n")
    (stage / "shares.json").write_text(json.dumps(shares, indent=1))
    (folder / "stage-notes.json").write_text(json.dumps(notes))
    for n in notes:
        print(n)
    print(f"\nRestored into {tree}; {len(shares)} folder(s) to share read-only.", flush=True)
    return rc_all


def _mounts_under(folder: Path) -> list[str]:
    """Mount points inside a folder (from /proc/self/mountinfo: the 5th field, spaces written as \\040)."""
    base = os.path.realpath(str(folder)).rstrip("/") + "/"
    out = []
    try:
        for line in open("/proc/self/mountinfo", encoding="utf-8", errors="replace"):
            parts = line.split()
            if len(parts) > 4:
                mp = re.sub(r"\\([0-7]{3})", lambda m: chr(int(m.group(1), 8)), parts[4])
                if mp.startswith(base):
                    out.append(mp)
    except OSError:
        return ["(the list of mounts couldn't be read)"]
    return out


def dr_unstage(folder: Path) -> int:
    """Close the read-only views and delete the restored files."""
    try:
        plan = json.loads((folder / "plan.json").read_text())
    except (OSError, ValueError):
        return 1
    stage = Path(plan["stage"])
    if not str(stage).startswith(("/var/tmp/bmdr-", "/tmp/bmdr-")):
        print(f"Refusing to delete {stage} (not a rehearsal folder).")
        return 1
    mnt = stage / "mnt"
    if mnt.is_dir():
        for mp in sorted(mnt.iterdir()):
            for cmd in (["fusermount3", "-u", str(mp)], ["fusermount", "-u", str(mp)], _dr_sudo() + ["umount", "-l", str(mp)]):
                if shutil.which(cmd[0]) or cmd[0] == "sudo":
                    if subprocess.run(cmd, stderr=subprocess.DEVNULL).returncode == 0:
                        break
    for pidf in stage.glob("mount*.pid"):
        with contextlib.suppress(OSError, ValueError, ProcessLookupError):
            pid = int(pidf.read_text())
            if str(stage).encode() in Path(f"/proc/{pid}/cmdline").read_bytes():      # (only ours: the number may be another program's)
                os.kill(pid, signal.SIGTERM)
    time.sleep(1)
    # (a view that couldn't be closed still shows a real copy inside the folder about to be deleted: nothing is
    # deleted then — said, to be closed by hand)
    left = _mounts_under(stage)
    if left:
        print("Not deleting the rehearsal's files: still mounted inside it — " + ", ".join(left) +
              f". Close them (sudo umount <path>), then end the rehearsal again.")
        return 1
    root = (stage / ".root").exists()
    if root:
        subprocess.run(_dr_sudo() + ["rm", "-rf", "--one-file-system", str(stage)])
    else:
        shutil.rmtree(stage, ignore_errors=True)
        if stage.exists():
            subprocess.run(_dr_sudo() + ["rm", "-rf", "--one-file-system", str(stage)])
    return 0


def dr_report_text(folder: Path) -> tuple[str, bool]:
    """report.json (from the VM) + timings + images + stage notes → the recovery report."""
    try:
        plan = json.loads((folder / "plan.json").read_text())
    except (OSError, ValueError):
        return "No rehearsal here.", False
    try:
        rep = json.loads((folder / "report.json").read_text())
    except (OSError, ValueError):
        rep = None
    try:
        notes = json.loads((folder / "stage-notes.json").read_text())
    except (OSError, ValueError):
        notes = []
    timings = []
    try:
        for line in (folder / "timings.txt").read_text().splitlines():
            s, _x, what = line.partition(" ")
            timings.append((int(s), what))
    except (OSError, ValueError):
        pass
    failed = next((w for _s, w in timings if w.startswith("FAILED")), "")
    L = [f"🚑 Recovery rehearsal “{plan['name']}” — {time.strftime('%Y-%m-%d %H:%M')}", ""]
    if rep is None:
        L.append("❌ It didn't get to the end" + (f": {failed[8:]}" if failed else " (no report from the VM)."))
        L += [""] + notes
        return "\n".join(L), False
    stacks = rep.get("stacks") or []
    iso = rep.get("isolation") or {}
    ok = bool(iso.get("ok")) and all(s.get("ok") for s in stacks) and all(sh.get("ok") for sh in rep.get("shares") or []) \
        and all(r.get("ok") for r in (rep.get("scratch") or {}).values())
    # (what didn't come back counts too: "Everything came back" was said after a restore that failed, or one never done)
    need = {str(it.get("src")) for it in plan["items"] if it["action"] == "scratch"}
    try:
        no_img = any(x.startswith("missing ") for x in (folder / "images.txt").read_text().split("\n"))
    except OSError:
        no_img = False
    ok = ok and need <= set(rep.get("scratch") or {}) and not failed and not no_img \
        and not any(str(n).startswith("⚠️") for n in notes) \
        and not any("couldn't be mounted" in str(n) or "couldn't put" in str(n) for n in rep.get("notes") or []) \
        and bool(stacks or rep.get("shares") or need or any(it["action"] in ("restore", "share") for it in plan["items"]))
    L.append(("✅ Everything came back." if ok else "⚠️ It came back with problems — details below.") +
             (f"  Time to recover: {_fmt_dur(timings[-1][0])}" if timings else ""))
    if len(timings) > 1:
        short = lambda w: w.split(" (")[0].split(";")[0].split(" — ")[0]  # noqa: E731
        L.append("   " + " · ".join(f"{_fmt_dur(timings[i + 1][0] - s)} {short(w)}"
                                   for i, (s, w) in enumerate(timings[:-1]) if not w.startswith("FAILED")))
    L.append("")
    L.append("🔌 Network: " + ("cut off ✅ — no internet, no LAN; only this computer reaches the VM" if iso.get("ok")
                              else "❌ NOT cut off (" + ", ".join(iso.get("leaks") or []) + ") — nothing was started"))
    L.append("📦 From: " + "; ".join(f"{s['label']} ({s.get('time', '')[:16].replace('T', ' ')})" for s in plan["sources"]))
    rsz = sum(it["size"] for it in plan["items"] if it["action"] == "restore")
    ssz = sum(it["size"] for it in plan["items"] if it["action"] == "share")
    L.append(f"   copied into the VM: {human_size(rsz)} · read-only from the backup: {human_size(ssz)}")
    for sh in rep.get("shares") or []:
        L.append(f"   {'✅' if sh.get('ok') else '❌'} {sh['target']} ← {'sync copy' if sh.get('kind') == 'sync' else 'backup'}"
                 f" ({sh.get('source', '')})" + ("" if sh.get("ok") else f": {sh.get('error', '')}"))
    try:
        imgs = (folder / "images.txt").read_text().split("\n")
        host = sum(1 for x in imgs if x.startswith("host ")); pulled = [x[7:] for x in imgs if x.startswith("pulled ")]
        miss = [x[8:] for x in imgs if x.startswith("missing ")]
        L.append(f"🐳 Images: {host} copied from this computer" + (f", {len(pulled)} downloaded (may be newer than "
                                                                   f"what you run: {', '.join(pulled)})" if pulled else "")
                 + (f", ❌ missing: {', '.join(miss)}" if miss else ""))
    except OSError:
        pass
    L.append("")
    for s in stacks:
        L.append(f"{'✅' if s.get('ok') else '⚠️'} {s['name']}" + (f" — {_fmt_dur(s['secs'])}" if s.get("secs") else "")
                 + ("   (compose file NOT in your backups)" if s.get("from_host") else ""))
        cs = s.get("containers") or []
        if cs:
            run_n = sum(1 for c in cs if c["state"] == "running" and c["health"] != "unhealthy")
            fin = sum(1 for c in cs if c.get("done"))
            L.append(f"     containers: {run_n} of {len(cs)} running" + (f", {fin} did its one job and ended" if fin else ""))
        for d in s.get("dbs") or []:
            if d.get("check"):
                L.append(f"     🗄 {d['service']}: " + ", ".join(f"{k} {v} tables" for k, v in d["tables"].items()))
            else:
                L.append(f"     🗄 {d['service']}: " + (f"loaded {os.path.basename(d.get('dump', ''))} ({d.get('detail')})"
                                                      if d.get("loaded") else f"❌ {d.get('detail')}"))
        im = s.get("immich")
        if im:
            L.append(f"     📷 Immich: web server {'answers ✅' if im.get('ping') else '❌ does not answer'}")
            if im.get("assets") is not None:
                L.append(f"     📷 {im['assets']:,} photos & videos in its database — " +
                         ("all files present ✅" if not im.get("missing") else f"❌ {im['missing']:,} files missing, e.g.:"))
                L += [f"          {x}" for x in im.get("missing_examples") or []]
            if im.get("oauth"):
                L.append(f"     🔑 {im['oauth']}")
            if im.get("admin_password"):
                L.append(f"     🔑 admin password for the rehearsal: {im['admin_password']}")
            elif im.get("admin_note"):
                L.append(f"     🔑 admin password couldn't be reset: {im['admin_note']}")
        for p in s.get("ports") or []:
            L.append(f"     🌐 {p['service']}: port {p['port']} → HTTP {p.get('http') or '—'}   "
                     f"(from your desktop: ssh -L {p['port']}:{DR_NET_ISO}.10:{p['port']} {getpass_user()}@"
                     f"{socket.gethostname()}  →  http://localhost:{p['port']})")
        L += [f"     • {n}" for n in s.get("notes") or []]
        for svc, lg in (s.get("logs") or {}).items():
            L.append(f"     ── last log lines of {svc}:")
            L += ["        " + x for x in lg.strip().splitlines()[-8:]]
    if "scratch" in rep:
        try:
            gst = json.loads((folder / "gateway-stats.json").read_text())
        except (OSError, ValueError):
            gst = {}
        L += ["", "🔑 Restored from scratch, in the VM, with only the repository passwords:"]
        for si, src in enumerate(plan["sources"]):
            if not any(it.get("src") == si and it["action"] == "scratch" for it in plan["items"]):
                continue
            r = (rep.get("scratch") or {}).get(str(si))
            g = gst.get(str(si), {})
            if g.get("error"):
                L.append(f"   ❌ {src['label']}: {g['error']}")
            elif not r:
                L.append(f"   ○ {src['label']}: not restored (dr-restore wasn't run for it)")
            elif not r.get("password_ok"):
                L.append(f"   ❌ {src['label']}: the password didn't open it ({r.get('tries')} tries) — check your "
                         "password sheet: in a real disaster this backup would be locked.")
            else:
                L.append(f"   {'✅' if r.get('ok') else '⚠️'} {src['label']}: {human_size(r.get('bytes') or 0)} in "
                         f"{_fmt_dur(r.get('secs') or 0)}" + ("" if r.get("ok") else f" ({r['problem']})" if r.get("problem") else
                                                                     f" (restic exit code {r.get('rc')})"))
            if g:
                L.append(f"      through the read-only gateway: {human_size(g.get('bytes') or 0)} read, "
                         f"{g.get('requests', 0)} requests, {g.get('refused', 0)} attempt(s) to change the repository "
                         "refused")
    if rep.get("disabled"):
        L += ["", "⏸ Switched off in the sandbox:"] + [f"   • {x}" for x in rep["disabled"]]
    syncs = [s for s in plan.get("syncs") or [] if s.get("share")]
    if syncs or notes or rep.get("notes"):
        L += ["", "📝 Notes:"]
        L += [f"   • {s['name']} is a sync, not a backup: its copy mirrors deletions and damage, so files deleted or "
              "encrypted on the source can't be brought back from it." for s in syncs]
        L += [f"   • {n}" for n in notes + (rep.get("notes") or [])]
    L += ["", f"Log in: {folder}/rehearse.sh ssh    ·    End it: {folder}/rehearse.sh down (the VM and the restored "
              "files hold copies of your passwords)"]
    return "\n".join(L), ok


def run_dr_report(folder: Path) -> int:
    text, ok = dr_report_text(folder)
    p = folder / "report.txt"
    fd = os.open(p, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
    with os.fdopen(fd, "w") as fh:
        fh.write(text + "\n")
    print("\n" + text)
    dr_note_result(folder, ok)
    return 0 if ok else 1


def dr_note_result(folder: Path, ok: bool) -> None:
    with contextlib.suppress(Exception):
        st = load_state()
        for r in st.get("rehearsals") or []:
            if r.get("dir") == str(folder):
                r.update(last_run=time.time(), last_ok=ok)
        save_state(st)


def run_dr_auto(folder: Path) -> int:
    """The monthly rehearsal: all the way, then removed again; the report goes to 🔔 Notifications."""
    env = {**os.environ, "BM_UNATTENDED": "1"}
    log = folder / "last-run.log.new"
    with open(log, "w") as fh:
        rc = subprocess.run(["bash", str(folder / "rehearse.sh"), "all"], env=env, cwd=folder, stdout=fh, stderr=subprocess.STDOUT).returncode
    with contextlib.suppress(OSError):      # (a rehearsal planned before answers with 1 and these words)
        if "This rehearsal is running already" in log.read_text(errors="replace"):
            rc = 75
    if rc == 75:      # (you're in the middle of one: its VM was ended under you)
        log.unlink(missing_ok=True)
        print("This rehearsal is running already: the monthly one is left out this time.")
        return 0
    os.replace(log, folder / "last-run.log")
    text, ok = dr_report_text(folder)
    down = subprocess.run(["bash", str(folder / "rehearse.sh"), "down"], env=env, cwd=folder, capture_output=True,
                          text=True)
    if down.returncode != 0:   # (restored files or a disk left behind: said in the report, never silent)
        ok = False
        text += "\n\n⚠️ Ending it didn't finish: " + (down.stdout.strip().splitlines() or ["see rehearse.sh down"])[-1]
    dr_note_result(folder, ok)     # (a run that stopped early wrote nothing: the page kept showing last month's ✅)
    state = load_state()
    send_notifications(state, f"🚑 Recovery rehearsal — {socket.gethostname()}" + ("" if ok else " (problems)"),
                       text[:3800], ok=ok, source="Recovery rehearsal")
    return 0 if ok else 1


def run_dr_cleanup(folder: Path) -> int:
    """After the monthly rehearsal's service ended, however it did: a run that was cut off is ended and said."""
    if os.environ.get("SERVICE_RESULT", "success") in ("success", "exit-code"):
        return 0       # (it got to its own end: removed and reported there)
    down = subprocess.run(["bash", str(folder / "rehearse.sh"), "down"], env={**os.environ, "BM_UNATTENDED": "1"}, cwd=folder,
                          capture_output=True, text=True)
    dr_note_result(folder, False)
    send_notifications(load_state(), f"🚑 Recovery rehearsal — {socket.gethostname()} (cut off)",
                       "The monthly recovery rehearsal was stopped before it finished (its 6 hours were up, or this computer was shut "
                       "down), so nothing is proven this month. " + ("What it had made was removed again." if down.returncode == 0 else
                       "⚠️ What it made couldn't all be removed: choose 🧹 End it on the Recovery rehearsal page."),
                       ok=False, source="Recovery rehearsal")
    return 0


def dr_timer_unit(slug: str) -> str:
    return f"backupmanager-rehearsal-{slug}"


def install_dr_timer(r: dict, on: bool) -> tuple[bool, str]:
    base = dr_timer_unit(dr_slug(r["name"]))
    timer = SYSTEMD_USER_DIR / f"{base}.timer"
    if not on:
        run_systemctl_user("disable", "--now", timer.name)
        timer.unlink(missing_ok=True)
        (SYSTEMD_USER_DIR / f"{base}.service").unlink(missing_ok=True)
        run_systemctl_user("daemon-reload")
        return True, "The monthly rehearsal is off."
    ok, err = install_job_script_copy()
    if not ok:
        return False, err
    py = app_python()
    SYSTEMD_USER_DIR.mkdir(parents=True, exist_ok=True)
    put_file(SYSTEMD_USER_DIR / f"{base}.service",
        f"[Unit]\nDescription=backupmanager: monthly recovery rehearsal {r['name']}\n\n"
        f"[Service]\nType=oneshot\nExecStart={py} {CFGBAK_JOB_BIN} --dr-auto {shlex.quote(r['dir'])}\n"
        # (cut off — its time was up, a shutdown: the VM and the restored files stayed, unsaid)
        f"ExecStopPost={py} {CFGBAK_JOB_BIN} --dr-cleanup {shlex.quote(r['dir'])}\n"
        "TimeoutStartSec=10h\nTimeoutStopSec=15min\n", None)
    put_file(timer, "[Unit]\nDescription=Monthly recovery rehearsal\n\n[Timer]\nOnCalendar=Sun *-*-01..07 03:23\n"
                     "Persistent=true\n\n[Install]\nWantedBy=timers.target\n", None)
    run_systemctl_user("daemon-reload")
    ok, out = run_systemctl_user("enable", "--now", timer.name)
    return ok, ("Every first Sunday of the month at 03:23." if ok else out)


class _ModuleAppMethods:     # (methods of BackupManagerApp — copied onto it when the module loads)
    # ----- 🚑 disaster-recovery rehearsal -----
    def _dr_show(self) -> None:
        rs = self.state.get("rehearsals") or []
        self.dr_items = rs
        try:
            t = self.query_one("#dr-table", DataTable)
        except Exception:
            return
        t.clear()
        for r in rs:
            icon = ("✅" if r.get("last_ok") else "⚠️") if r.get("last_run") else "○"
            t.add_row(icon, r["name"], ", ".join(r.get("from") or [])[:70],
                      time.strftime("%Y-%m-%d %H:%M", time.localtime(r["last_run"])) if r.get("last_run") else "never",
                      "monthly" if r.get("monthly") else "when you ask", r["dir"])
        if not rs:
            t.add_row("", "No rehearsal planned yet — ➕ Plan a Rehearsal", "", "", "", "")
        try:
            self.query_one("#dr-summary", Label).update(
                f"{len(rs)} rehearsal(s)" + ("" if os.path.exists("/dev/kvm") else
                                            "   ·   ⚠️ no /dev/kvm here: VMs would be very slow (virtualization off, or "
                                            "this is itself a VM without nested virtualization)"))
        except Exception:
            pass

    def _dr_pick(self) -> dict | None:
        r = self._table_row("dr-table", getattr(self, "dr_items", []))
        if not r:
            rs = self.state.get("rehearsals") or []
            r = rs[0] if len(rs) == 1 else None
        if not r:
            self.set_status("Pick a rehearsal in the table first (or ➕ Plan one).")
        return r

    def _dr_new(self) -> None:
        srcs = dr_sources(self.state)
        if not srcs:
            self._result("🚑 Recovery rehearsal", False, "There's nothing to restore from yet: it uses your restic, "
                         "Backrest, borg or kopia backups. (A sync job's copy can be added in the next step.)")
            return
        fields = [
            {"kind": "note", "value": "Rebuilds your setup from your backups in a throw-away VM that can't reach your "
                                      "network: configs and containers restored, databases loaded from their dumps, "
                                      "big folders read-only straight from the backup. Nothing on this computer or in "
                                      "your backups is changed. First: which backups? The newest restore point of each "
                                      "is used."},
            {"kind": "input", "id": "name", "label": "Name:", "value": "my-server"},
            {"kind": "input", "id": "dir", "label": "Folder for its scripts:", "value": str(DR_DIR_DEFAULT / "my-server")},
        ]
        for i, (kind, j, dests) in enumerate(srcs):
            fields.append({"kind": "select", "id": f"s{i}",
                           "label": f"{'restic (Backrest)' if kind == 'backrest' else kind}: {j.get('plan_id') or j['name']}",
                           "value": "-", "options": [("— not used", "-")] + [
                               (f"from {d[:60]}", str(k + 1)) for k, d in enumerate(dests)]})
        store_opts, store_fields = vm_store_fields("", "", "bmdr")
        fields += [
            {"kind": "select", "id": "mode", "label": "How much comes back:", "value": "light",
             "options": [("💡 Light — configs & app data copied; big folders read-only straight from the backup",
                          "light"),
                         ("📦 Full — really restore everything, onto a disk of its own (needs the space; downloads "
                          "the whole restore point)", "full"),
                         ("🔑 From scratch — YOU restore inside the VM with only the repository passwords, through a "
                          "read-only gateway (restic)", "scratch")]},
            {"kind": "select", "id": "threshold", "label": "Light: folders bigger than this are shared read-only:",
             "value": "2", "options": [("1 GB", "1"), ("2 GB", "2"), ("5 GB", "5"), ("20 GB", "20")]},
            {"kind": "select", "id": "ram", "label": "Memory for the VM:", "value": "4096",
             "options": [("2 GB", "2048"), ("4 GB", "4096"), ("8 GB (Immich with face recognition & search)", "8192"),
                         ("16 GB", "16384")]},
        ] + store_fields

        def validate(v: dict) -> str | None:
            if not v["name"].strip():
                return "Give it a name."
            if not os.path.expanduser(v["dir"].strip()).startswith("/"):
                return "Use a full path for the folder."
            if all(v.get(f"s{i}") in ("-", None) for i in range(len(srcs))):
                return "Pick at least one backup to restore from."
            d = os.path.expanduser(v["dir"].strip())
            if os.path.isdir(d) and os.listdir(d) and not os.path.exists(os.path.join(d, "rehearse.sh")):
                return "That folder has other things in it — pick an empty or new one."
            # (the VM, its stage folder and its timer are named from the rehearsal's name: two names that come out the
            # same would share them — running one would take the other's VM down and delete its restored files)
            slug = dr_slug(v["name"].strip())
            recs = self.state.get("rehearsals") or []
            here = next((r for r in recs if os.path.realpath(r.get("dir", "")) == os.path.realpath(d)), None)
            twin = next((r for r in recs if r is not here and dr_slug(r.get("name", "")) == slug), None)
            if twin:
                return (f"The rehearsal '{twin.get('name')}' would use the same VM ({'bmdr-' + slug}) — pick a "
                        "different name.")
            if os.path.exists(os.path.join(d, "rehearse.sh")) and (not here or dr_slug(here.get("name", "")) != slug):
                # (re-planned into another rehearsal's folder: its VM, restored copies and timer would be left
                # behind with nothing pointing at them)
                return ("That folder holds another rehearsal's scripts — pick a new folder, or end and remove that "
                        "rehearsal first.")
            if not str(v.get("store", "")).strip():
                return "Choose where the VM's disks go: a ZFS pool, a Btrfs file system or a folder."
            sk, sw, _f = vm_store_choice(store_opts, v)
            if not sw:
                return "Type the folder for the VM's disks."
            return vm_store_problem(sk, sw)

        def go(v: dict | None) -> None:
            if not v:
                return
            chosen = [(kind, j, int(v[f"s{i}"])) for i, (kind, j, _d) in enumerate(srcs) if v.get(f"s{i}") not in ("-", None)]
            v["store_kind"], v["store_where"], _f = vm_store_choice(store_opts, v)
            if any(k == "backrest" for k, _j, _i in chosen) and not self._prime_sudo():
                return
            self.set_status("🚑 Looking through the backups (every file is listed once — big backups take a while)…")
            self._dr_scan(v, chosen)
        self.push_screen(FormModal("🚑 Plan a recovery rehearsal", fields, "Look through them", "success", validate), go)

    @work(thread=True, exclusive=True, group="dr-scan")
    def _dr_scan(self, v: dict, chosen: list) -> None:
        threshold = int(float(v["threshold"]) * 1024 ** 3)
        plan = {"name": v["name"].strip(), "sources": [], "items": [], "stacks": [], "syncs": [], "host_files": [],
                "ram": int(v["ram"]), "cpus": 2, "immich_ml": False, "mode": v.get("mode", "light"),
                "store_kind": v["store_kind"], "store": v["store_where"],
                "stage": f"/var/tmp/bmdr-{dr_slug(v['name'])}", "created": time.time()}
        problems, roots_real = [], []
        dump_steps = db_dump_steps(self.state)
        for kind, j, idx in chosen:
            src = {"kind": kind, "job": j["name"], "idx": idx,
                   "label": (j.get("plan_id") or j["name"]) + (" (Backrest)" if kind == "backrest" else f" ({kind})")}
            ctx = dr_ctx(self.state, src)
            snaps, err = snap_list(ctx) if ctx else (None, "job not found")
            if not snaps:
                why = (err or "").strip()[-200:] or (no_snaps_why(ctx) if ctx else "")
                problems.append(f"❌ {src['label']}: no restore point found ({why})")
                continue
            snap = snaps[0]
            src.update(snap_id=snap["id"], short_id=snap.get("short_id") or snap["id"][:8], time=snap.get("time", ""),
                       paths=snap.get("paths") or ctx.get("sources") or ["/"])
            self.call_from_thread(self.set_status, f"🚑 Listing {src['label']} ({src['time'][:16]})…")
            entries, err = dr_walk(ctx, snap)
            if not entries:
                problems.append(f"❌ {src['label']}: couldn't list its files ({err.strip()[-200:]})")
                continue
            si = len(plan["sources"])
            plan["sources"].append(src)
            maps = ctx.get("maps") or []
            roots_real += [dr_target(p, maps) for p in src["paths"]]
            have = {p for p, _t, _s in entries}
            skip = set()
            for cp in sorted(p for p, t, _s in entries if t == "file" and os.path.basename(p) in DR_COMPOSE_NAMES)[:12]:
                text = dr_read(ctx, snap, cp) or ""
                envp = os.path.dirname(cp) + "/.env"
                st = dr_stack(cp, text, (dr_read(ctx, snap, envp) or "") if envp in have else "", maps)
                if st["immich"]:
                    has_dump = any(p.startswith(st["upload_snap"] + "/backups/") and p.endswith(".sql.gz") for p in have)
                    if has_dump or dump_steps:
                        skip.add(st["dbdata_snap"])
                plan["stacks"].append(st)
            if plan["mode"] == "scratch" and kind == "backrest":
                # (its repository is opened by root: the gateway can't serve it to the VM, and that only came out after the
                # VM was built)
                problems.append(f"ℹ️ {src['label']}: a Backrest plan can't be restored from scratch inside the VM yet - its files are "
                                "restored on this computer and copied in instead.")
            items = dr_plan_items(entries, src["paths"], skip, threshold,
                                  {os.path.dirname(dr_unmap(st["file"], maps)) for st in plan["stacks"]},
                                  # (with a newer restic the names go in a list, not on a command line)
                                  20000 if ctx["kind"] == "restic" and restic_version() >= (0, 17, 0) else 2000)
            for it in items:
                it.update(src=si, target=dr_target(it["path"], maps), overlay=True)
                if plan["mode"] == "full" and it["action"] == "share":
                    it["action"] = "restore"
                if plan["mode"] == "scratch" and kind == "restic" and it["action"] == "restore":
                    it["action"] = "scratch"
            plan["items"] += items
        dumps = [{"container": st_["container"], "type": st_["type"], "user": st_.get("user") or "",
                  # this container's own dated dumps only (never db-old's for db, never a before-restore copy)
                  "globs": [os.path.expanduser(st_["folder"]).rstrip("/") + f"/{dump_prefix(st_['container'])}-"
                            "[0-9][0-9][0-9][0-9]-[0-9][0-9]-[0-9][0-9]_[0-9][0-9][0-9][0-9][0-9][0-9].sql.gz"]}
                 for _k, _j, st_ in dump_steps]
        for st in plan["stacks"]:
            st["dumps"] = dumps
        have_files = {st["file"] for st in plan["stacks"]}
        host = dr_host_stacks()
        if host is None:
            problems.append("⚠️ Docker / Podman couldn't list the compose stacks that run here: one whose compose file is in no backup isn't "
                            "named below.")
        for hs in host or []:
            if hs["file"] in have_files:
                continue
            files, envt = [hs["file"]], ""
            try:
                text = Path(hs["file"]).read_text(errors="replace")
                if os.path.lexists(hs["dir"] + "/.env"):
                    files.append(hs["dir"] + "/.env")
                    envt = Path(files[1]).read_text(errors="replace")
            except OSError as e:      # (root's: without it the stack would start as another one)
                problems.append(f"⚠️ {hs['name'] or hs['dir']} runs here and its compose file isn't in these backups. It can't be taken from "
                                f"this computer for the rehearsal either: {files[-1]} can't be read ({e.strerror or e}).")
                continue
            st = dr_stack(hs["file"], text, envt, [])
            st.update(name=hs["name"] or st["name"], from_host=True, start=False, dumps=dumps)
            plan["stacks"].append(st)
            plan["host_files"].append({"name": st["name"], "files": files})
        for sj in self.state.get("syncs", []):
            dests = sync_dests(sj)
            srcp = str(sj.get("source", ""))
            if not dests or not srcp.startswith("/"):
                continue
            covered = any(srcp == r or srcp.startswith(r.rstrip("/") + "/") for r in roots_real)
            plan["syncs"].append({"name": sync_name(sj), "source": srcp, "dest": dests[0], "share": not covered})
        self.call_from_thread(self._dr_review, v, plan, problems)

    def _dr_review(self, v: dict, plan: dict, problems: list[str]) -> None:
        self.set_status("")
        if not plan["sources"]:
            self._result("🚑 Recovery rehearsal", False, "\n".join(problems) or "Nothing to restore from.")
            return
        items = sorted(plan["items"], key=lambda it: it["target"])[:90]
        rsz = sum(it["size"] for it in plan["items"] if it["action"] == "restore")
        ssz = sum(it["size"] for it in plan["items"] if it["action"] == "share")
        full = plan["mode"] == "full"
        if plan["mode"] == "scratch":
            scz = sum(it["size"] for it in plan["items"] if it["action"] == "scratch")
            problems.append(f"🔑 From scratch: you'll restore {human_size(scz)} yourself in the VM, with only the "
                            "repository passwords (have your password sheet ready). The VM reaches your real "
                            "repositories through a read-only gateway on this computer — it never gets your cloud or "
                            "ssh logins, and anything that would change a repository is refused. Borg and kopia jobs "
                            "are restored by this computer as in Light.")
        fields = [{"kind": "note", "value": (("\n".join(problems) + "\n\n") if problems else "") + (
                   f"📦 Full restore: {human_size(rsz)} is really restored, onto a disk of its own. You can still mark "
                   "folders 'share read-only' or 'leave out' to make it smaller." if full else
                   f"Suggested: copy {human_size(rsz)} into the VM, share {human_size(ssz)} read-only straight from the "
                   "backup. Shared folders get a throw-away writable layer, so apps that write next to them still work "
                   "and nothing of yours changes.")}]
        for k, it in enumerate(items):
            fields.append({"kind": "select", "id": f"i{k}", "value": it["action"],
                           "label": f"{it['target']}{' (its own files)' if it.get('files_only') else ''}  "
                                    f"{human_size(it['size'])}" + (f" — {it['why']}" if it.get("why") else ""),
                           "options": ([("🔑 you restore it in the VM", "scratch")] if plan["mode"] == "scratch" and
                                       plan["sources"][it["src"]]["kind"] == "restic" else []) +
                                      [("📥 copy into the VM", "restore"), ("👁 share read-only", "share"),
                                       ("✖ leave out", "skip")]})
        if len(plan["items"]) > len(items):
            fields.append({"kind": "note", "value": f"[dim]…and {len(plan['items']) - len(items)} more, as suggested.[/dim]"})
        if plan["stacks"]:
            fields.append({"kind": "note", "value": "[bold]Container stacks to start[/bold]"})
        for k, st in enumerate(plan["stacks"]):
            extra = (" — Immich: database from its dump, OAuth switched off, admin password reset, every photo's file "
                     "checked" if st["immich"] else "") + \
                ("  ⚠️ compose file NOT in your backups (would come from this computer)" if st.get("from_host") else "")
            fields.append({"kind": "checkbox", "id": f"st{k}", "value": st["start"], "label": f"▶ {st['name']}  "
                                                                                            f"({st['dir']}){extra}"})
        if any(st["immich"] for st in plan["stacks"]):
            fields.append({"kind": "checkbox", "id": "ml", "value": False,
                           "label": "   Also Immich's machine learning (face recognition, smart search) — big, needs 8 GB"})
        if plan["syncs"]:
            fields.append({"kind": "note", "value": "[bold]Sync jobs[/bold] — their copy can stand in for the source, "
                                                    "read-only (a sync isn't a backup: the report says what that means)"})
        for k, sy in enumerate(plan["syncs"]):
            fields.append({"kind": "checkbox", "id": f"sy{k}", "value": sy["share"],
                           "label": f"👁 {sy['name']}: share its copy {sy['dest']} as {sy['source']}"})
        fields.append({"kind": "note", "value": "[dim]Every backup job, sync and timer that comes back with the files is "
                                                "switched off in the VM; backup / sync / update containers aren't started.[/dim]"})

        def go(r: dict | None) -> None:
            if not r:
                return
            for k, it in enumerate(items):
                it["action"] = r.get(f"i{k}", it["action"])
            apply_rest(r)
            need, free, need_tmp, free_tmp = dr_space(plan)
            where = plan["store"] + (" (ZFS pool)" if plan["store_kind"] == "zvol" else "")
            body = (f"Space: about {human_size(need)} is needed where the VM's disks go ({where}); "
                    + (f"{human_size(free)} is free there." if free is not None else "free space unknown.")
                    + (f"\nThe light restore is staged in /var/tmp first: {human_size(need_tmp)} needed, "
                       f"{human_size(free_tmp or 0)} free." if need_tmp else ""))
            short = (free is not None and need > free) or (bool(need_tmp) and free_tmp is not None and need_tmp > free_tmp)
            if plan["mode"] == "full":
                body += ("\n\n📦 A full restore:\n"
                         f"• reads the whole restore point ({human_size(dr_restore_bytes(plan))}) from where it's stored. "
                         "From a cloud that takes time, and providers like B2, S3 or Wasabi may charge for downloads.\n"
                         "• only reads your backups (restic --no-lock, borg --bypass-lock): nothing in them changes. Your "
                         "passwords and cloud logins stay on this computer — the VM never gets them, so nothing in the "
                         "sandbox could ever change or delete a backup.\n"
                         "• writes it all onto a thin data disk in the place above, which grows as it fills.\n"
                         "• leaves a full copy of your data and passwords there until 🧹 End It.")
            if short:
                self._confirm("🚑 Not enough space for this rehearsal", body +
                              "\n\n❌ NOT ENOUGH SPACE: the restore would fill it up and stop half-way — and a full "
                              "disk disturbs everything else on it (a full ZFS pool or Btrfs file system especially). "
                              "Make room, pick another place, or 'share read-only' / 'leave out' more folders.",
                              "Plan it anyway", write, variant="error",
                              footer="Nothing is restored until you run it — the space is checked again then.")
            elif plan["mode"] == "full":
                self._confirm("📦 Plan a full restore?", body, "Plan it", write, variant="warning")
            else:
                write()

        def apply_rest(r: dict) -> None:
            for k, st in enumerate(plan["stacks"]):
                st["start"] = bool(r.get(f"st{k}"))
            plan["host_files"] = [h for h in plan["host_files"]
                                  if any(s["name"] == h["name"] and s["start"] for s in plan["stacks"])]
            for k, sy in enumerate(plan["syncs"]):
                sy["share"] = bool(r.get(f"sy{k}"))
            plan["immich_ml"] = bool(r.get("ml"))
            if plan["immich_ml"]:
                plan["ram"] = max(plan["ram"], 8192)

        def write() -> None:
            d = Path(os.path.expanduser(v["dir"].strip()))
            py = app_python()
            # (planned again with its disk somewhere else: only the OLD script knows where the first one's is — replaced first,
            # that disk stayed, with your restored files on it, and "End it" said it was gone)
            with contextlib.suppress(OSError, ValueError):
                old = json.loads((d / "plan.json").read_text())
                if (old.get("store"), old.get("store_kind")) != (plan.get("store"), plan.get("store_kind")) and \
                        (d / "rehearse.sh").is_file():
                    if not self._run_terminal_steps([lab_cmd(["bash", str(d / "rehearse.sh"), "down"])],
                                                    "🧹 Ending the earlier rehearsal first (its disk is in another place)."):
                        self._result("🚑 Recovery rehearsal", False, "The earlier rehearsal couldn't be ended, so nothing was changed. "
                                     "Choose 🧹 End it, then plan again.")
                        return
            try:
                d.mkdir(parents=True, exist_ok=True)
                os.chmod(d, 0o700)
                for name, text in dr_files(plan, py, str(running_script_path())).items():
                    (d / name).write_text(text)
                    (d / name).chmod(0o755 if name.endswith((".sh", ".py")) else 0o600)
            except OSError as e:
                self._result("🚑 Recovery rehearsal", False, f"Couldn't write {d}: {e.strerror or e}")
                return
            rs, olds = [], []
            for x in self.state.get("rehearsals") or []:
                (olds if os.path.realpath(x.get("dir", "")) == os.path.realpath(d) else rs).append(x)
            rec = {"name": plan["name"], "dir": str(d), "from": [s["label"] for s in plan["sources"]],
                   "created": time.time()}
            # (its monthly run goes on with the new plan, and the page says so — the last result doesn't: this plan isn't
            # proven yet. The timer is looked at too: a version before this one forgot it here while it kept running)
            said, unit = "", SYSTEMD_USER_DIR / dr_timer_unit(dr_slug(plan["name"]))
            with contextlib.suppress(OSError):      # (a rehearsal of the same name in another folder has a timer too: not this one's)
                if unit.with_name(unit.name + ".timer").exists() and \
                        f" --dr-auto {shlex.quote(str(d))}\n" in unit.with_name(unit.name + ".service").read_text():
                    rec["monthly"] = True
            if rec.get("monthly") or any(x.get("monthly") for x in olds):
                # (planned again under another name: the old name's timer would run on, and nothing here could stop it)
                moved = [x for x in olds if x.get("monthly") and dr_slug(x["name"]) != dr_slug(plan["name"])]
                for x in moved:
                    install_dr_timer(x, False)
                if plan["mode"] == "scratch":
                    if rec.pop("monthly", False) or len(moved) < sum(bool(x.get("monthly")) for x in olds):
                        install_dr_timer(rec, False)
                    said = " Its monthly run is turned off: a from-scratch rehearsal needs you."
                else:
                    good, why = install_dr_timer(rec, True) if moved else (True, "")
                    rec["monthly"] = good
                    said = " It still runs every month." if good else f" ⚠️ Its monthly run couldn't be turned on again: {why}"
            rs.append(rec)
            self.state["rehearsals"] = rs
            save_state(self.state)
            log_activity("Rehearsal", f"Recovery rehearsal planned: {plan['name']} ({d})")
            self._dr_show()
            self._menu_fns(f"🚑 {plan['name']} is planned — its scripts are in {d}.{said}", [
                ("▶ Run it now (builds the VM, restores, starts, checks — asks for sudo)", lambda: self._dr_run(rec)),
                ("📖 What it will do", lambda: self._show_text("🚑 " + plan["name"], (d / "README.md").read_text())),
                ("Later", lambda: None)])
        self.push_screen(FormModal(f"🚑 {plan['name']}: what comes back, and how", fields, "Write the plan", "success"), go)

    def _dr_run(self, r: dict | None = None) -> None:
        r = r or self._dr_pick()
        if not r:
            return
        d = Path(r["dir"])
        try:
            plan = json.loads((d / "plan.json").read_text())
        except (OSError, ValueError):
            self._result("🚑 Recovery rehearsal", False, f"Its plan is missing ({d}/plan.json).")
            return
        user_mounts = any(it["action"] == "share" and plan["sources"][it["src"]]["kind"] != "backrest"
                          for it in plan["items"]) or any(s.get("share") and not s["dest"].startswith(("/", "~"))
                                                           for s in plan.get("syncs") or [])
        try:
            fuse_ok = bool(re.search(r"^\s*user_allow_other", Path("/etc/fuse.conf").read_text(), re.M))
        except OSError:
            fuse_ok = False

        need, free, need_tmp, free_tmp = dr_space(plan)
        short = (free is not None and need > free) or (bool(need_tmp) and free_tmp is not None and need_tmp > free_tmp)

        def start() -> None:
            if short:
                self._confirm("🚑 Not enough space", f"This rehearsal needs about {human_size(need)} in {plan['store']} "
                              f"({human_size(free or 0)} free)" + (f" and {human_size(need_tmp)} in /var/tmp "
                                                                   f"({human_size(free_tmp or 0)} free)" if need_tmp else "")
                              + ". It would fill it up and stop half-way — and a full disk disturbs everything else on "
                              "it.", "Run it anyway", lambda: self._vm_preflight(lambda: go()), variant="error",
                              footer="Make room or re-plan with fewer folders copied instead.")
            else:
                self._vm_preflight(lambda: go())

        def go() -> None:
            ok = self._run_terminal_steps([lab_cmd(["bash", str(d / "rehearse.sh"), "all"])],
                                          f"🚑 Recovery rehearsal '{r['name']}' — build the VM, restore, start, check "
                                          "(the first time downloads Ubuntu; big restores take a while).")
            text, good = dr_report_text(d)
            if (d / "report.json").exists() or not ok:
                r.update(last_run=time.time(), last_ok=bool(good))
                save_state(self.state)
            self._dr_show()
            log_activity("Rehearsal", f"{r['name']}: " + ("everything came back" if good else "problems"))
            self._dr_after(r, ok)

        if user_mounts and not fuse_ok:
            self._confirm("🚑 Let the VM read the backup's read-only view?",
                          "The big folders are opened read-only straight from the backup (restic / borg / kopia / rclone "
                          "mount, as you). The program that hands them to the VM runs as root, and FUSE only lets it see "
                          "your mount when /etc/fuse.conf allows it — one line:\n\n    user_allow_other\n\n"
                          "It lets programs you start share their mounts with other users when they ask for it "
                          "(--allow-other); nothing else changes. Undo: delete the line.\n\n"
                          "Command: sudo sh -c \"grep -q '^user_allow_other' /etc/fuse.conf || echo user_allow_other >> "
                          "/etc/fuse.conf\"\n\nOr cancel, and choose 'copy' or 'leave out' for the big folders instead.",
                          "Add the line and run",
                          lambda: (self._run_terminal_steps([["sudo", "sh", "-c", "grep -q '^user_allow_other' "
                                                              "/etc/fuse.conf 2>/dev/null || echo user_allow_other >> "
                                                              "/etc/fuse.conf"]]), start()), variant="warning")
        else:
            start()

    def _dr_after(self, r: dict, ran: bool) -> None:
        d = Path(r["dir"])
        text, good = dr_report_text(d)
        self._menu_fns(("✅ " if good else "⚠️ ") + f"Rehearsal '{r['name']}' " +
                       ("finished" if ran else "stopped early") + " — the VM keeps running until you end it", [
                           ("📄 The recovery report", lambda: self._show_text("🚑 " + r["name"], text)),
                           ("🖥 Log in to the VM", lambda: self._dr_ssh(r)),
                           ("🧹 End it now (removes the VM and the restored files)", lambda: self._dr_down(r)),
                           ("Keep it running to try things", lambda: None)])

    def _dr_report(self, r: dict | None = None) -> None:
        r = r or self._dr_pick()
        if r:
            self._show_text("🚑 " + r["name"], dr_report_text(Path(r["dir"]))[0])

    def _dr_ssh(self, r: dict | None = None) -> None:
        r = r or self._dr_pick()
        if not r:
            return
        with self.suspend():
            print("\n🚑 Logging in to the rehearsal VM (user dr; sudo works). Leave with exit.\n", flush=True)
            subprocess.run(lab_cmd(["bash", str(Path(r["dir"]) / "rehearse.sh"), "ssh"]), cwd=r["dir"])
        self.refresh()

    def _dr_down(self, r: dict | None = None) -> None:
        r = r or self._dr_pick()
        if not r:
            return
        if not (Path(r["dir"]) / "rehearse.sh").is_file():
            self._result("🧹 End the rehearsal", False, self._dr_left_text(r) + "\n\nTo take it off the list: 🗑 Remove this rehearsal.")
            return
        self._confirm(f"🧹 End the rehearsal '{r['name']}'?",
                      "Removes the rehearsal VM and its disk, closes the read-only views of your backups and deletes the "
                      "restored copies on this computer (they hold copies of your passwords). Your backups, your real "
                      "folders and the plan stay — run it again any time.", "🧹 End it",
                      lambda: (self._run_terminal_steps([lab_cmd(["bash", str(Path(r["dir"]) / "rehearse.sh"), "down"])]),
                               self._dr_show()), variant="warning")

    def _dr_left_text(self, r: dict) -> str:
        """A rehearsal whose scripts were deleted by hand can't be ended from here: what may still be there, by name."""
        n = "bmdr-" + dr_slug(r.get("name", ""))
        return (f"Its scripts are gone ({r['dir']}/rehearse.sh), so it can't be ended from here. If it was running, these may "
                f"still be there — they hold copies of your data and passwords:\n\n  • the virtual machine {n} (virsh -c "
                f"qemu:///system list --all)\n  • its disks: files or ZFS volumes named {n} and {n}-data, where you chose to put "
                f"them\n  • the restored files in /var/tmp/{n}. First look for views of your backups still open in it (findmnt | grep "
                f"{n}) and close those (sudo umount <path>), then delete it")

    def _dr_row_menu(self) -> list:
        r = self._table_row("dr-table", getattr(self, "dr_items", []))
        if not r:
            return []

        def monthly() -> None:
            on = not r.get("monthly")
            try:
                if on and json.loads((Path(r["dir"]) / "plan.json").read_text()).get("mode") == "scratch":
                    self._result("🗓 Monthly rehearsal", False, "A from-scratch rehearsal needs you (you type the "
                                 "passwords and restore) — it can't run on its own. Plan a Light or Full one for the "
                                 "monthly check.")
                    return
            except (OSError, ValueError):
                pass

            def apply() -> None:
                ok, msg = install_dr_timer(r, on)
                if ok:
                    r["monthly"] = on
                    save_state(self.state)
                self._dr_show()
                self._result("🗓 Monthly rehearsal", ok, msg)
            if on:
                self._confirm("🗓 Rehearse every month?",
                              "On the first Sunday of each month at 03:23 it builds the VM, restores, starts and checks "
                              "everything, removes it all again, and sends the recovery report to 🔔 Notifications.\n\n"
                              "Unattended, it can't type a sudo password: it needs sudo without a password for the steps "
                              "that use it (the VM's disk, Backrest plans, read-only views of sync copies) — or it "
                              "stops and the report says where. Your user must be in the libvirt group.",
                              "Turn it on", apply, variant="primary")
            else:
                apply()

        def forget() -> None:
            if (Path(r["dir"]) / "rehearse.sh").is_file():      # (else: not a rehearsal's folder any more — left alone)
                shutil.rmtree(r["dir"], ignore_errors=True)
            self.state["rehearsals"] = [x for x in self.state.get("rehearsals") or [] if x is not r]
            save_state(self.state)
            self._dr_show()

        def remove() -> None:
            if not (Path(r["dir"]) / "rehearse.sh").is_file():      # (deleted by hand: nothing here can end it any more)
                self._confirm(f"🗑 Take '{r['name']}' off the list?", self._dr_left_text(r) + ".\n\nTaking it off the list turns its "
                              "monthly run off and deletes nothing else.", "Take it off",
                              lambda: (install_dr_timer(r, False), forget()), variant="warning")
                return
            ok = self._run_terminal_steps([lab_cmd(["bash", str(Path(r["dir"]) / "rehearse.sh"), "down"])])
            was = r.pop("monthly", False)
            install_dr_timer(r, False)
            save_state(self.state)
            if not ok:   # (something's left — restored files, a disk: the folder and record stay to end it again)
                self._result("🧹 Remove the rehearsal", False, "Not everything could be removed (see the terminal "
                             "output). The rehearsal stays listed — choose 🧹 End it / Remove again once it can be." +
                             (" Its monthly run is turned off." if was else ""))
                self._dr_show()
                return
            forget()
        return [("▶ Run it now", lambda: self._dr_run(r)), ("📄 The last recovery report", lambda: self._dr_report(r)),
                ("🖥 Log in to the VM", lambda: self._dr_ssh(r)),
                ("🧹 End it (remove the VM and the restored files)", lambda: self._dr_down(r)),
                (("🗓 Stop the monthly rehearsal" if r.get("monthly") else "🗓 Rehearse every month…"), monthly),
                ("📖 What it does / its scripts", lambda: self._show_text("🚑 " + r["name"], (
                    Path(r["dir"]) / "README.md").read_text() if (Path(r["dir"]) / "README.md").exists() else "—")),
                ("🗑 Remove this rehearsal (VM, restored files and its folder)", lambda: self._confirm(
                    f"🗑 Remove '{r['name']}'?", f"Ends it if it's running and deletes {r['dir']}. Your backups aren't "
                    "touched.", "Remove", remove, variant="warning"))]

    def _vm_preflight(self, then) -> None:
        """Before a throw-away VM is built: tools installed (offers to install them), libvirt running, you allowed to use it, KVM."""
        deps = ["libvirt", "virtinst", "qemu-img", "curl", "ssh"]
        if not self.require_dep_ids(deps, "A throw-away VM for the recovery rehearsal"):
            return
        self._vm_preflight_check(then)

    @work(thread=True, exclusive=True, group="vm-preflight")
    def _vm_preflight_check(self, then) -> None:
        rc, out = _run_quiet(lab_cmd(["virsh", "-c", "qemu:///system", "list", "--all"]), timeout=30)
        kvm = os.path.exists("/dev/kvm")
        if rc == 0:
            if not kvm:
                self.call_from_thread(self._confirm, "🐢 No hardware virtualization",
                                      "/dev/kvm doesn't exist: virtualization is off in the BIOS/UEFI (Intel VT-x / "
                                      "AMD-V), or this is itself a VM without nested virtualization. It still "
                                      "works, but very slowly (software emulation).", "Build it anyway", then, "warning")
            else:
                self.call_from_thread(then)
            return
        user = getpass_user()
        groups = _run_quiet(["id", "-nG", user], timeout=10)[1].split()
        in_group = "libvirt" in groups or os.geteuid() == 0 or lab_cmd(["x"]) != ["x"]
        has_group = _run_quiet(["getent", "group", "libvirt"], timeout=10)[0] == 0
        svc = next((u for u in ("libvirtd", "virtqemud") if _run_quiet(
            ["systemctl", "list-unit-files", f"{u}.service"], timeout=10)[1].count(f"{u}.service")), "libvirtd")
        active = _run_quiet(["systemctl", "is-active", f"{svc}.service"], timeout=10)[1].strip() == "active" or \
            _run_quiet(["systemctl", "is-active", f"{svc}.socket"], timeout=10)[1].strip() == "active"
        steps: list[list[str]] = []
        why = []
        if not active:
            steps.append(["sudo", "systemctl", "enable", "--now", f"{svc}.socket" if svc == "virtqemud"
                          else f"{svc}.service"])
            why.append(f"• start the libvirt service ({svc}) and start it at boot")
        if has_group and not in_group:
            steps.append(["sudo", "usermod", "-aG", "libvirt", user])
            why.append(f"• add you ({user}) to the 'libvirt' group, so its VMs run without root — this applies "
                       "to new logins; this time it starts with it already (sg libvirt)")
        if not steps:
            self.call_from_thread(self._result, "🔁 Recovery rehearsal", False,
                                  f"libvirt is installed but doesn't answer:\n{out.strip()[-600:]}\n\nTry: "
                                  f"sudo systemctl restart {svc} — then try again.")
            return

        def go() -> None:
            self._run_terminal_steps(steps, "Getting libvirt ready for the recovery rehearsal")
            self._vm_preflight_check(then)   # check again (and build) once it answers
        self.call_from_thread(
            self._confirm, "libvirt needs two settings", "To run the rehearsal's VM, these system settings change:\n"
            + "\n".join(why) + "\n\nCommands:\n" + "\n".join("  " + shlex.join(c) for c in steps) +
            "\n\nUndo later: sudo gpasswd -d " + user + " libvirt ; sudo systemctl disable --now " + svc,
            "Do it", go, "warning")

_attach_app_methods(_ModuleAppMethods)
