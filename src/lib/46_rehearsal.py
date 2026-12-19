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


