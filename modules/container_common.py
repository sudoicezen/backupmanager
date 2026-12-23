"""backupmanager module: container_common — the shared Docker / Podman pages.

Loaded by backupmanager after its SHA-256 matches; `bm` is the main script (its widgets, windows and helpers).
Docker and Podman use (almost) the same command line, so both pages come from here; docker.py / podman.py only
switch a page on for their runtime.
"""
import json
import os
import re
import shlex
import shutil
import subprocess
import threading
import time

MODULE_VERSION = 2


# ---------------------------------------------------------------------------------------------------------------
# talking to the runtime
class Engine:
    def __init__(self, name: str):
        self.name = name              # "docker" or "podman"
        self.base = [name]            # becomes ["sudo", "-n", name] when the socket needs root
        self.compose: list[str] | None = None
        self.problem = ""
        self.failed = ""              # why the last list couldn't be read (a list is None then, never an empty one)
        self.rootless = name == "podman"   # (root inside a container is you outside: set for docker in detect)

    def run(self, *args: str, timeout: int = 60) -> tuple[int, str]:
        try:
            r = subprocess.run(self.base + list(args), capture_output=True, text=True, timeout=timeout)
            return r.returncode, (r.stdout or "") + (r.stderr if r.returncode else "")
        except FileNotFoundError:
            return 127, f"{self.name} isn't installed"
        except subprocess.TimeoutExpired:
            return 124, f"{self.name} {' '.join(args[:2])} didn't answer within {timeout}s"

    def detect(self, app, ask: bool = True) -> bool:
        """Can we talk to it, and how (directly, or with sudo)? Also finds the compose command. ask: the sudo password may be
        asked for (it takes the screen: never on the page's own timed refresh)."""
        if not shutil.which(self.name):
            self.problem = f"{self.name} isn't installed on this computer."
            return False
        self.base = [self.name]
        rc, out = self.run("ps", "-q", timeout=20)
        if rc != 0 and self.name == "podman":
            # (rootless podman keeps YOUR containers in your own storage: sudo would switch to root's — another set
            # altogether — and back up or restore the wrong ones without a word. The real problem is said instead)
            last = out.strip().splitlines()[-1] if out.strip() else "podman ps failed"
            self.problem = (f"Podman (as you) didn't answer: {last[:200]} — your containers live in your own "
                            "storage, so it isn't retried as root (that would show root's containers, not yours). "
                            "Try `podman ps` in a terminal. After a podman update, `podman system migrate` often fixes it (it stops "
                            "your running containers).")
            return False
        if rc != 0 and re.search(r"permission denied|connect to the docker daemon|Cannot connect", out, re.I):
            if subprocess.run(["sudo", "-n", "true"], capture_output=True).returncode != 0:
                if not ask:
                    self.problem = (f"{self.name} needs your sudo password here (your user isn't in the '{self.name}' group) — "
                                    "press 🔄 Refresh to give it.")
                    return False
                ok = app.call_from_thread(app._prime_sudo)
                if not ok:
                    self.problem = (f"{self.name} needs root here (your user isn't in the '{self.name}' group) and "
                                    "no sudo password was given.")
                    return False
            self.base = ["sudo", "-n", self.name]
            rc, out = self.run("ps", "-q", timeout=20)
        if rc != 0:
            self.problem = out.strip().splitlines()[-1] if out.strip() else f"{self.name} ps failed"
            return False
        self.problem = ""
        if self.name == "docker":
            rc, info = self.run("info", "--format", "{{json .SecurityOptions}}", timeout=20)
            self.rootless = rc == 0 and "rootless" in info
        # (Podman: podman-compose first — `podman compose` may hand the work to Docker's own compose tool, which talks
        # to the DOCKER daemon unless told otherwise: "start" on the Podman page could start the stack under Docker)
        if self.name == "podman" and shutil.which("podman-compose"):
            self.compose = (["sudo", "-n"] if self.base[0] == "sudo" else []) + ["podman-compose"]
        elif self.run("compose", "version", timeout=20)[0] == 0:
            self.compose = self.base + ["compose"]
        elif shutil.which(f"{self.name}-compose"):
            self.compose = (["sudo", "-n"] if self.base[0] == "sudo" else []) + [f"{self.name}-compose"]
        else:
            self.compose = None
        return True

    # -- lists, normalised between docker's one-JSON-per-line and podman's JSON arrays. Each is None when it couldn't be
    # asked (no sudo any more, the service stopped or is restarting): "no answer" read as "there are none" showed running
    # stacks as down
    def _ask_rows(self, *args: str, timeout: int = 60) -> list[dict] | None:
        rc, out = self.run(*args, "--format", "json" if self.name == "podman" else "{{json .}}", timeout=timeout)
        rows = self._json_rows(out) if rc == 0 else None
        if rows is None:
            last = [x for x in out.strip().splitlines() if x.strip()][-1:] if rc else ["an answer that can't be read"]
            self.failed = f"{self.name} {' '.join(x for x in args if not x.startswith('-'))}: {(last or ['no answer'])[0].strip()[:200]}"
        return rows

    def _json_rows(self, out: str) -> list[dict] | None:
        out = out.strip()
        if not out:
            return []
        if out.startswith("["):
            try:
                return json.loads(out)
            except ValueError:
                return None
        rows = []
        for line in out.splitlines():
            try:
                rows.append(json.loads(line))
            except ValueError:
                pass
        return rows or None

    def containers(self) -> list[dict] | None:
        got, rows = self._ask_rows("ps", "-a", "--no-trunc"), []
        if got is None:
            return None
        for c in got:
            names = c.get("Names")
            name = names[0] if isinstance(names, list) and names else (names or c.get("Name") or "")
            labels = c.get("Labels") or {}
            if isinstance(labels, str):
                labels = _labels_from_string(labels)
            ports = c.get("Ports") or ""
            if isinstance(ports, list):
                ports = ", ".join(f"{p.get('host_port', '')}->{p.get('container_port', '')}/{p.get('protocol', 'tcp')}"
                                  if p.get("host_port") else f"{p.get('container_port', '')}/{p.get('protocol', 'tcp')}"
                                  for p in ports)
            status = c.get("Status") or ""
            state = (c.get("State") or "").lower()
            if isinstance(c.get("State"), dict):
                state = (c["State"].get("Status") or "").lower()
            nets = c.get("Networks") or ""
            nets = [n for n in (nets if isinstance(nets, list) else nets.split(",")) if n]
            rows.append({"id": c.get("ID") or c.get("Id") or "", "name": name, "image": c.get("Image") or "",
                         "networks": nets,
                         "state": state, "status": status, "ports": ports.replace("0.0.0.0:", "").replace(":::", ""),
                         "labels": labels or {}, "image_id": c.get("ImageID") or ""})
        return rows

    def stats(self) -> dict[str, tuple[str, str]]:
        res = {}
        for s in self._ask_rows("stats", "--no-stream", timeout=40) or []:      # (no answer: the two columns stay empty)
            name = s.get("Name") or s.get("name") or ""
            res[name] = (s.get("CPUPerc") or s.get("cpu_percent") or s.get("CPU") or "",
                         (s.get("MemUsage") or s.get("mem_usage") or s.get("MemPerc") or "").split(" / ")[0])
        return res

    def images(self) -> list[dict] | None:
        got, rows = self._ask_rows("images"), []
        if got is None:
            return None
        for i in got:
            if "Repository" in i:
                ref = f"{i.get('Repository')}:{i.get('Tag')}"
                size = i.get("Size") or ""
                created = i.get("CreatedSince") or i.get("CreatedAt") or ""
            else:
                names = i.get("Names") or i.get("RepoTags") or []
                ref = names[0] if names else "<none>:<none>"
                sz = i.get("Size") or 0
                size = bm.human_size(int(sz)) if isinstance(sz, (int, float)) else str(sz)
                created = i.get("CreatedSince") or i.get("CreatedAt") or ""
            rows.append({"id": (i.get("ID") or i.get("Id") or "").replace("sha256:", "")[:12], "ref": ref,
                         "size": size, "created": created, "dangling": ref.startswith("<none>")})
        return rows

    def _unused(self, *args: str) -> set[str] | None:
        rc, out = self.run(*args)
        if rc != 0 and "filter" in out.lower():
            return set()                # (an older version that doesn't know this filter: none is called unused, the list itself is fine)
        if rc != 0:
            self.failed = f"{self.name} {args[0]} ls: {(out.strip().splitlines() or ['no answer'])[-1][:200]}"
            return None
        return set(out.split())

    def volumes(self) -> list[dict] | None:
        got = self._ask_rows("volume", "ls")
        unused = self._unused("volume", "ls", "-q", "--filter", "dangling=true") if got is not None else None
        if got is None or unused is None:
            return None
        vols = [{"name": v.get("Name") or v.get("name") or "", "driver": v.get("Driver") or v.get("driver") or ""} for v in got]
        for v in vols:
            v["unused"] = v["name"] in unused
        return vols

    def networks(self) -> list[dict] | None:
        got = self._ask_rows("network", "ls")
        unused = self._unused("network", "ls", "--filter", "dangling=true", "--format", "{{.Name}}") if got is not None else None
        if got is None or unused is None:
            return None
        nets = [{"name": n.get("Name") or n.get("name") or "", "driver": n.get("Driver") or n.get("driver") or ""} for n in got]
        for n in nets:
            n["unused"] = n["name"] in unused and n["name"] not in ("bridge", "host", "none", "podman")
            n["subnet"] = ""
        if nets:
            rc, out = self.run("network", "inspect", *[n["name"] for n in nets])
            try:
                info = {(d.get("Name") or d.get("name")): d for d in json.loads(out)} if rc == 0 else {}
            except ValueError:
                info = {}
            for n in nets:
                d = info.get(n["name"]) or {}
                subs = [c.get("Subnet") for c in ((d.get("IPAM") or {}).get("Config") or []) if c.get("Subnet")] + \
                       [c.get("subnet") for c in (d.get("subnets") or []) if c.get("subnet")]
                n["subnet"] = ", ".join(subs)
                n["internal"] = bool(d.get("Internal") or d.get("internal"))
        return nets

    def inspect(self, *names: str) -> list[dict] | None:
        """What it knows of these containers or images; one that's gone is left out. None: nothing came back, so it couldn't be
        asked (or none of them is there) — never "they have no folders"."""
        # (stdout only: one container gone between ps and inspect makes docker exit 1, print the others as JSON on
        # stdout and the error on stderr. With the service away it prints an empty list, and exits 1)
        err = ""
        try:
            r = subprocess.run(self.base + ["inspect", *names], capture_output=True, text=True, timeout=60)
            txt, err = (r.stdout or "").strip(), (r.stderr or "").strip()
            got = json.JSONDecoder().raw_decode(txt, txt.index("["))[0] if "[" in txt else []
            if got or (r.returncode == 0 and "[" in txt):
                return got
        except (OSError, subprocess.TimeoutExpired, ValueError) as e:
            err = str(e)
        self.failed = f"{self.name} inspect: {(err.splitlines() or ['no answer'])[-1][:200]}"
        return None

    def inspect_one(self, name: str) -> dict | None:
        """One container's or image's details, or None when it couldn't be asked."""
        return (self.inspect(name) or [None])[0]


def container_data_paths(info: dict) -> list[str]:
    """The folders and volumes a container keeps its data in (not sockets, devices or system files)."""
    skip = ("/var/run/docker.sock", "/run/docker.sock", "/etc/localtime", "/etc/timezone", "/dev", "/proc", "/sys",
            "/run/podman", "/etc/hosts", "/etc/resolv.conf")
    out = []
    for m in info.get("Mounts") or []:
        src = m.get("Source") or ""
        if not src or any(src == x or src.startswith(x + "/") for x in skip) or src.endswith(".sock"):
            continue
        if m.get("Type") not in ("bind", "volume"):
            continue
        # (unnamed volumes too: a database started without -v keeps everything in one. Some hold only a cache — a little
        # more to back up, never a database left out)
        out.append(src)
    out = sorted(set(out))
    # drop paths inside another one in the list
    return [p for p in out if not any(p != q and (p.rstrip("/") + "/").startswith(q.rstrip("/") + "/") for q in out)]


def compose_from_inspect(info: dict, img: dict) -> tuple[str, str]:
    """A compose.yaml (and .env) that recreates a container from `inspect` output."""
    def q(v) -> str:   # (a value as YAML — and $ written $$: compose fills $VAR in from this computer otherwise,
        # so `sh -c "app --port $PORT"` would start with a different command)
        def esc(x):
            return x.replace("$", "$$") if isinstance(x, str) else [esc(y) for y in x] if isinstance(x, list) else x
        return json.dumps(esc(v))
    cfg, host = info.get("Config") or {}, info.get("HostConfig") or {}
    icfg = img.get("Config") or {}
    name = (info.get("Name") or "app").lstrip("/")
    svc = re.sub(r"[^a-z0-9_-]", "", name.lower()) or "app"
    y = [f"services:\n  {svc}:", f"    image: {q(cfg.get('Image') or info.get('ImageName') or '')}",
         f"    container_name: {q(name)}"]
    rp = (host.get("RestartPolicy") or {}).get("Name") or ""
    if rp and rp != "no":
        y.append(f"    restart: {rp}")
    img_env = set(icfg.get("Env") or [])
    env = [e for e in (cfg.get("Env") or []) if e not in img_env and not e.startswith(("PATH=", "HOSTNAME=",
                                                                                       "container="))]
    if env:
        y.append("    env_file: .env")
    nm = host.get("NetworkMode") or ""
    nets = [n for n in ((info.get("NetworkSettings") or {}).get("Networks") or {})
            if n not in ("bridge", "podman", "default", "host", "none")]
    if nm in ("host", "none") or nm.startswith(("container:", "service:")):
        y.append(f"    network_mode: {q(nm)}")
    pb = host.get("PortBindings") or {}
    ports = []
    for cport, binds in sorted(pb.items()):
        for b in binds or []:
            hp, hip = b.get("HostPort") or "", b.get("HostIp") or ""
            cp, proto = (cport.split("/") + ["tcp"])[:2]
            spec = (f"{hip}:" if hip and hip not in ("0.0.0.0", "::") else "") + (f"{hp}:" if hp else "") + cp + \
                ("" if proto == "tcp" else f"/{proto}")
            if spec not in ports:
                ports.append(spec)
    if ports and nm != "host":
        y.append("    ports:\n" + "\n".join(f"      - {q(p)}" for p in ports))
    vols, named = [], []
    for m in info.get("Mounts") or []:
        dst, ro = m.get("Destination") or "", "" if m.get("RW", True) else ":ro"
        if m.get("Type") == "bind":
            vols.append(f"{m.get('Source')}:{dst}{ro}")
        elif m.get("Type") == "volume" and m.get("Name"):
            # (an unnamed one by its ID: left out, the new container started on an empty one — a database gone)
            vols.append(f"{m['Name']}:{dst}{ro}")
            named.append(m["Name"])
    if vols:
        y.append("    volumes:\n" + "\n".join(f"      - {q(v)}" for v in vols))
    if nets and not y[-1].startswith("    network_mode"):
        y.append("    networks:\n" + "\n".join(f"      - {q(n)}" for n in nets))
    for key, val in (("cap_add", host.get("CapAdd")), ("security_opt", host.get("SecurityOpt")),
                     ("extra_hosts", host.get("ExtraHosts"))):
        if val:
            y.append(f"    {key}:\n" + "\n".join(f"      - {q(x)}" for x in val))
    devs = [f"{d.get('PathOnHost')}:{d.get('PathInContainer')}" for d in host.get("Devices") or []]
    if devs:
        y.append("    devices:\n" + "\n".join(f"      - {q(d)}" for d in devs))
    if host.get("Privileged"):
        y.append("    privileged: true")
    if cfg.get("User") and cfg.get("User") != icfg.get("User"):
        y.append(f"    user: {q(cfg['User'])}")
    if cfg.get("Entrypoint") and cfg.get("Entrypoint") != icfg.get("Entrypoint"):
        y.append(f"    entrypoint: {q(cfg['Entrypoint'])}")
    if cfg.get("Cmd") and cfg.get("Cmd") != icfg.get("Cmd"):
        y.append(f"    command: {q(cfg['Cmd'])}")
    labels = {k: v for k, v in (cfg.get("Labels") or {}).items()
              if k not in (icfg.get("Labels") or {}) and not k.startswith(("com.docker.compose.", "io.podman.",
                                                                            "org.opencontainers."))}
    if labels:
        y.append("    labels:\n" + "\n".join(f"      {q(k)}: {q(v)}" for k, v in sorted(labels.items())))
    if nets and not any(l.startswith("    network_mode") for l in y):
        y.append("networks:\n" + "\n".join(f"  {q(n)}:\n    external: true" for n in nets))
    if named:
        y.append("volumes:\n" + "\n".join(f"  {q(n)}:\n    external: true    # the existing volume, data and all"
                                          for n in sorted(set(named))))
    return "\n".join(y) + "\n", "".join(_env_line(e) + "\n" for e in env)


def _labels_from_string(text: str) -> dict:
    """docker ps gives labels as one "k=v,k2=v2" string — and a value may hold commas itself: compose's list of
    config files ("a.yml,a.override.yml") was cut after the first, so ▶ Up / Update / restore ran without the
    override (its volumes, ports, env — an app could come back on empty data). A piece that isn't "key=" is the
    previous value going on."""
    out: dict = {}
    last = None
    for part in text.split(","):
        m = re.match(r"^([A-Za-z][A-Za-z0-9_.\-/]*)=(.*)$", part, re.S)
        if m:
            last = m.group(1)
            out[last] = m.group(2)
        elif last is not None:
            out[last] += "," + part
    return out


def stack_project_name(name: str) -> str:
    """A compose project's name: lowercase letters, digits, - and _ only (compose refuses "my.app"), no - or _ at
    the ends — one rule everywhere, so a stack is always saved and run under the same name."""
    return re.sub(r"[^a-z0-9_-]", "-", (name or "").lower()).strip("-_") or "stack"


def _env_line(e: str) -> str:
    """NAME=value for a .env file: values with spaces, #, quotes or $ are quoted so compose reads them as-is."""
    k, _, v = e.partition("=")
    if not re.search(r"[\s#'\"$\\]", v):
        return f"{k}={v}"
    if "'" not in v:
        return f"{k}='{v}'"
    return k + '="' + v.replace("\\", "\\\\").replace('"', '\\"').replace("$", "$$") + '"'


def mounts_inside(folder: str) -> list[str]:
    """Where something else is mounted at or below this folder (a disk, a NAS share, a bind mount)."""
    try:
        lines = open("/proc/self/mounts", encoding="utf-8", errors="surrogateescape").read().splitlines()
    except OSError:
        return []
    f = folder.rstrip("/")
    out = [re.sub(r"\\([0-7]{3})", lambda m: chr(int(m.group(1), 8)), ln.split(" ")[1]) for ln in lines if ln.count(" ") > 1]
    return sorted({m for m in out if m == f or m.startswith(f + "/")})


def _inside(path: str, folder: str) -> bool:
    """Is path (as it really is) inside folder (as it really is)?"""
    rp, rf = os.path.realpath(path), os.path.realpath(folder).rstrip("/")
    return bool(rf) and rp.startswith(rf + "/")


def stacks_from(containers: list[dict]) -> list[dict]:
    """Compose projects, from the labels compose puts on its containers."""
    st: dict[str, dict] = {}
    for c in containers:
        lab = c["labels"]
        proj = lab.get("com.docker.compose.project") or lab.get("io.podman.compose.project")
        # (compose only makes names like this — anything else is a label set by hand (an image's own labels are
        # inherited), never a stack: its name ends up in shell commands)
        if not proj or not re.fullmatch(r"[a-z0-9][a-z0-9_-]*", proj):
            continue
        # (the folder and files come from labels too — an image's own labels can name any path: only a full path is a
        # folder, and only files inside it count; nothing outside it is ever offered for deleting)
        d = lab.get("com.docker.compose.project.working_dir", "")
        d = d if isinstance(d, str) and d.startswith("/") and "\n" not in d else ""
        # (as full paths: podman-compose writes them relative to the folder — compose.yaml → <folder>/compose.yaml)
        files = [os.path.join(d, f) for f in (x.strip() for x in str(lab.get(
                 "com.docker.compose.project.config_files", "")).split(",")) if f and d and "\n" not in f and
                 (_inside(os.path.join(d, f), d) or f.endswith((".yml", ".yaml")))]
        # (also the ones outside the folder, or links: left out, the stack was started again without what they hold — its
        # volumes, its ports, whole services. Only DELETING keeps to the folder: see _delete_form)
        s = st.setdefault(proj, {"name": proj, "dir": d, "files": ",".join(files), "containers": [], "running": 0})
        s["containers"].append(c)
        s["running"] += c["state"] == "running"
    return sorted(st.values(), key=lambda s: s["name"])


def map_stack_dirs(stacks: list[dict], infos: list[dict]) -> None:
    """A stack run by a manager inside a container (Dockhand, Dockge, Portainer…) carries THAT container's paths in
    its labels (/app/data/stacks/x) — no such folder here. Mapped back to the real folder through the containers' bind
    mounts: every mount whose path is a prefix (longest first) and whose folder exists here; a container that controls
    Docker (has its socket) is preferred — that's the manager; two different real folders left = ambiguous, not
    guessed. The manager is remembered: such a stack is changed in its manager, not from here."""
    binds = []
    for info in infos:
        name = (info.get("Name") or "").lstrip("/")
        ms = info.get("Mounts") or []
        ctl = any(str(m.get("Source", "")).endswith("docker.sock") or str(m.get("Destination", "")).endswith(
            "docker.sock") for m in ms)
        for m in ms:
            if m.get("Type") == "bind" and m.get("Source") and m.get("Destination"):
                binds.append((m["Destination"].rstrip("/") or "/", m["Source"].rstrip("/") or "/", name, ctl))

    def to_host(p: str) -> tuple[str, str, bool]:
        """(host path, manager, ambiguous)"""
        hits = []
        for dest, src, name, ctl in binds:
            if dest != "/" and (p == dest or p.startswith(dest + "/")):
                host = src + p[len(dest):]
                if os.path.exists(host):
                    hits.append((len(dest), ctl, host, name))
        if not hits:
            return "", "", False
        best = max(h[0] for h in hits)
        hits = [h for h in hits if h[0] == best]
        if any(h[1] for h in hits):
            hits = [h for h in hits if h[1]]
        if len({h[2] for h in hits}) > 1:
            return "", "", True
        return hits[0][2], hits[0][3], False
    for st in stacks:
        d = st.get("dir") or ""
        if not d or os.path.isdir(d):
            continue
        host, mgr, amb = to_host(d)
        if host and os.path.isdir(host):
            st["label_dir"], st["dir"], st["managed_by"] = d, host, mgr
            st["files"] = ",".join(to_host(f)[0] or f for f in (st.get("files") or "").split(",") if f)
        else:
            st["dir_missing"] = True
            if amb:
                st["dir_ambiguous"] = True


def health_flag(c: dict) -> str:
    st = c["status"].lower()
    if c["state"] == "running":
        if "unhealthy" in st:
            return "❌"
        if "restarting" in st:
            return "⚠️"
        return "✅"
    if c["state"] in ("restarting",):
        return "⚠️"
    if c["state"] in ("exited", "dead") and re.search(r"exited \((?!0\))", st):
        return "❌"
    return "○"


# ---------------------------------------------------------------------------------------------------------------
# the page

# ---------------------------------------------------------------------------------------------------------------
# compose file checks (work without PyYAML; PyYAML, when installed, adds exact syntax-error positions)
# ---------------------------------------------------------------------------------------------------------------
# files a container writes: yours, so a backup running as you can read them (owner, 2026-12-14). Tested for real:
# rootful Docker + LinuxServer/hotio with PUID/PGID, or user: "uid:gid"; rootless Podman: root inside = you outside,
# keep-id for an image with its own user, and for LinuxServer images keep-id + user "0:0" + PUID/PGID (keep-id alone
# or PUID=0 broke the app; PUID alone wrote as a sub-id neither you nor root owns)
PUID_IMAGES = re.compile(r"(^|/)(linuxserver|hotio)/", re.I)     # lscr.io/linuxserver/…, ghcr.io/hotio/…, hotio/…
DB_IMAGES = re.compile(r"postgres|postgis|timescale|pgvecto|mysql|mariadb|mongo|redis|valkey|influxdb|clickhouse|"
                       r"elasticsearch|opensearch|couchdb|cassandra|neo4j|rabbitmq|mssql", re.I)
# (mounts that are never "your folders a container writes into": its socket, the clock, devices, read-only ones)
NOT_DATA_MOUNT = re.compile(r"^(/var/run|/run|/dev|/proc|/sys|/etc/localtime|/etc/timezone)(/|$)|\.sock$")
# folders a one-time chown -R must never be suggested for (shared with others, or the system's)
CHOWN_NEVER = {"/", "/etc", "/usr", "/var", "/run", "/dev", "/proc", "/sys", "/boot", "/lib", "/lib64", "/bin",
               "/sbin", "/home", "/mnt", "/media", "/srv", "/opt", "/root", "/tmp", "/var/lib", "/var/run"}


def chown_safe(src: str, home: str, stack_dir: str = "") -> bool:
    """A folder a one-time chown -R may be suggested for: a folder inside your home (not your home itself) or inside
    the stack's own folder — never /, a system folder, a shared top folder or a file."""
    try:
        r = os.path.realpath(src)
    except OSError:
        return False
    if not os.path.isdir(r) or r in CHOWN_NEVER or r.startswith(("/etc/", "/usr/", "/proc/", "/sys/", "/dev/",
                                                                   "/boot/", "/run/", "/var/run/", "/var/lib/")):
        return False
    h = os.path.realpath(home).rstrip("/")
    for base in [h] + ([os.path.realpath(stack_dir).rstrip("/")] if stack_dir else []):
        if base and base not in CHOWN_NEVER and r.startswith(base + "/"):
            return True
    return False


def _root_user(u: str) -> bool:
    return (u or "").split(":")[0] in ("", "0", "root")


def run_as_you(image: str, engine: str, rootless: bool, uid: int, gid: int, image_user: str = "") -> dict:
    """What a container needs so the files it writes are yours: {"how", "keys" (compose service settings), "env"
    (PUID/PGID), "args" (for a plain run), "why"}. how: puid / user / keepid / keepid-puid / fine / db / subid."""
    plan = {"how": "fine", "keys": {}, "env": {}, "args": [], "why": ""}
    if DB_IMAGES.search(image or ""):
        plan.update(how="db", why="a database image starts as root, then writes as its own user (its folder is "
                    "private to it) — back it up with a dump step (💾 Back up a container's data), not as files")
        return plan
    puid = bool(PUID_IMAGES.search(image or ""))
    if engine == "podman" or rootless:
        if not puid:
            if image_user and not _root_user(image_user):
                if engine == "podman":
                    plan.update(how="keepid", keys={"userns_mode": "keep-id"}, args=["--userns=keep-id"],
                                why=f"the image runs as its own user ({image_user}); keep-id makes that user you")
                else:
                    plan.update(how="subid", why=f"the image runs as its own user ({image_user}), which rootless "
                                "Docker gives a sub-id that neither you nor root owns; rootful Docker with "
                                f'user: "{uid}:{gid}" or Podman\'s keep-id makes it you')
            else:
                plan["why"] = (f"rootless {engine.capitalize()}: root inside the container is you on this computer, "
                               "so its files are yours already")
            return plan
        if engine == "podman":
            plan.update(how="keepid-puid", keys={"userns_mode": "keep-id", "user": "0:0"},
                        env={"PUID": str(uid), "PGID": str(gid)}, args=["--userns=keep-id", "--user", "0:0"],
                        why="LinuxServer/hotio images start as root and then switch to PUID: keep-id makes your "
                            "PUID you on this computer, user 0:0 lets the image start the way it expects")
        else:
            plan.update(how="subid", why="rootless Docker gives this image's PUID user a sub-id that neither you "
                        "nor root owns; rootful Docker with PUID/PGID, or Podman (keep-id), makes it you")
        return plan
    if puid:
        plan.update(how="puid", env={"PUID": str(uid), "PGID": str(gid)},
                    why="LinuxServer/hotio images run their app as PUID/PGID")
    else:
        plan.update(how="user", keys={"user": f"{uid}:{gid}"}, args=["--user", f"{uid}:{gid}"],
                    why="many images run fine as you, but not all (the official nginx doesn't); if this one won't "
                        "start (\"permission denied\" in its logs) it needs root to start: take the user: line out")
    return plan


def run_as_compose_lines(plan: dict, indent: str = "    ") -> list[str]:
    return [f'{indent}{k}: "{v}"' for k, v in plan["keys"].items()]


# ---------------------------------------------------------------------------------------------------------------
# 🔄 moving a compose stack from Docker to rootless Podman (the owner, 2026-12-14: one stack at a time, checks first,
# the Docker copy kept until you remove it, undo written before anything changes)
def podman_move_check(stack: dict, infos: list[dict], uid: int, home: str, unpriv_start: int = 1024) -> dict:
    """What moving this stack to rootless Podman runs into. {"blockers": [...], "notes": [...], "folders": [the
    bind-mounted folders its containers write to — given to you], "restart": bool}. Pure: everything it needs is
    passed in (the stack, its containers' inspect output)."""
    blockers, notes, folders, restart = [], [], [], False
    policies: dict[str, str] = {}   # (each container's restart setting, to put back exactly if the move is undone)
    if not stack.get("dir") or not stack.get("files"):
        blockers.append("Its folder or compose file isn't known (it wasn't started with compose here) — "
                        "🧩 Turn a container into a compose stack first.")
    for info in infos:
        name = (info.get("Name") or "").lstrip("/")
        hc = info.get("HostConfig") or {}
        img = str((info.get("Config") or {}).get("Image") or "")
        rp = hc.get("RestartPolicy") or {}
        pol = str(rp.get("Name") or "no")
        if pol == "on-failure" and rp.get("MaximumRetryCount"):
            pol = f"on-failure:{rp['MaximumRetryCount']}"
        policies[name] = pol or "no"
        if pol.split(":")[0] in ("always", "unless-stopped", "on-failure"):
            restart = True
        for m in info.get("Mounts") or []:
            src = str(m.get("Source") or "")
            if src.endswith((".sock", "docker.sock")) or "docker.sock" in src:
                blockers.append(f"{name} talks to Docker itself ({src}) — it manages Docker, so it can't run "
                                "under Podman as it is.")
            elif m.get("Type") == "volume":
                blockers.append(f"{name} keeps data in the named volume '{m.get('Name')}' — in a folder only "
                                "root may open, so it can't be carried over as you. Move it into a folder first "
                                "(💾 Volumes › Back up, then mount a folder in the compose file).")
            elif m.get("Type") == "bind" and m.get("RW") is not False and not NOT_DATA_MOUNT.search(src) \
                    and os.path.isdir(src):
                if not chown_safe(src, home, stack.get("dir", "")):
                    blockers.append(f"{name} writes to {src}, which isn't a folder of yours alone (a system or "
                                    "shared folder) — rootless Podman runs it as you, so it would need to be yours.")
                elif src not in folders:
                    folders.append(src)
        for _cport, binds in (hc.get("PortBindings") or {}).items():
            for b in binds or []:
                try:
                    hp = int(str(b.get("HostPort") or "0").split("-")[0])
                except ValueError:
                    hp = 0
                if 0 < hp < unpriv_start:
                    blockers.append(f"{name} uses host port {hp} — below {unpriv_start}, rootless Podman may not "
                                    "use it (a system setting changes that: sysctl net.ipv4.ip_unprivileged_port_start"
                                    f"={hp} — not changed for you).")
        if hc.get("Privileged") or hc.get("Devices"):
            notes.append(f"{name} uses devices or runs privileged — that may not work rootless; check it after.")
        if PUID_IMAGES.search(img):
            notes.append(f"{name} is a LinuxServer / hotio image: under rootless Podman the files it writes belong "
                         "to a sub-id, not you, unless its compose has userns_mode: keep-id + user: \"0:0\" (its 🧑 "
                         "menu entry shows the lines).")
    return {"blockers": list(dict.fromkeys(blockers)), "notes": list(dict.fromkeys(notes)), "folders": folders,
            "restart": restart, "policies": policies}


def stack_services(containers: list[dict]) -> dict[str, int]:
    """How many containers each service of a stack has, from compose's labels."""
    out: dict[str, int] = {}
    for c in containers:
        sv = (c.get("labels") or {}).get("com.docker.compose.service") or c.get("name", "")
        out[sv] = out.get(sv, 0) + 1
    return out


def _podman_answer(*args: str) -> tuple[int, str]:
    """(exit code, output) of a quick podman question; one that hangs is an answer too (not an app that ends)."""
    return bm._run_quiet(["podman", *args], timeout=30)


def podman_stack_services(project: str, running_only: bool = True) -> dict[str, int]:
    """The same count for a stack podman-compose started (by its labels — it names containers proj_svc_1, not Docker's
    proj-svc-1, so names can't be compared)."""
    rc, txt = _podman_answer("ps", *([] if running_only else ["-a"]), "--filter", f"label=io.podman.compose.project={project}",
                             "--format", '{{index .Labels "com.docker.compose.service"}}')
    out: dict[str, int] = {}
    for sv in txt.split() if rc == 0 else []:
        out[sv] = out.get(sv, 0) + 1
    return out


def services_missing(want: dict[str, int], have: dict[str, int]) -> list[str]:
    return sorted(sv for sv, n in want.items() if have.get(sv, 0) < n)


def podman_undo_script(owners: list[tuple[str, str]], uid: int, gid: int, tops: list[str] | None = None) -> str:
    """The exact undo of giving folders to you: one chown per entry whose owner was someone else. owners: (uid:gid,
    path) as `find -printf '%U:%G\\0%p\\0'` gave them. tops: the stack's folders — a file whose folder no longer
    leads inside one of them (a folder swapped for a link to /etc while the stack ran as you) is skipped, never
    chowned as root."""
    # (every line on its own: a file the app deleted or renamed since — a log, a journal — is said and skipped, never
    # the end of the undo; the exit code says whether anything was skipped)
    lines = ["#!/bin/sh", "# Puts back who owned each file before the move to Podman (run it with sudo).", "bad=0"]
    if tops:
        pats = " | ".join(shlex.quote(os.path.realpath(t).rstrip("/")) + "|" + shlex.quote(os.path.realpath(t).rstrip("/") + "/") + "*"
                          for t in tops)
        tops_exact = " | ".join(shlex.quote(os.path.realpath(t).rstrip("/")) for t in tops)
        # (a stack folder itself counts too — `find` lists it first; its own owner must come back)
        lines.append(f'inside() {{ case "$(realpath -m -- "$1")" in {tops_exact}) return 0 ;; esac; '
                     f'case "$(realpath -m -- "$(dirname -- "$1")")" in {pats}) return 0 ;; esac; return 1; }}')
    for og, path in owners:
        if og != f"{uid}:{gid}":
            q = shlex.quote(path)
            guard = f"inside {q} && " if tops else ""
            lines.append(f"{guard}chown -h {shlex.quote(og)} {q} 2>/dev/null || {{ echo \"skipped (gone or changed): \"{q}; "
                         "bad=1; }")
    lines.append('[ "$bad" = 0 ] && echo "All owners put back." || echo "Done — the files above were skipped."')
    lines.append('exit "$bad"')
    return "\n".join(lines) + "\n"


COMPOSE_TOP = {"version", "name", "services", "networks", "volumes", "configs", "secrets", "include", "models"}
SERVICE_KEYS = set("""annotations attach blkio_config build cap_add cap_drop cgroup cgroup_parent command configs
container_name cpu_count cpu_percent cpu_period cpu_quota cpu_rt_period cpu_rt_runtime cpu_shares cpus cpuset
credential_spec depends_on deploy develop device_cgroup_rules devices dns dns_opt dns_search domainname driver_opts
entrypoint env_file environment expose extends external_links extra_hosts gpus group_add healthcheck hostname image
init ipc isolation labels label_file links logging mac_address mem_limit mem_reservation mem_swappiness memswap_limit
models network_mode networks oom_kill_disable oom_score_adj pid pids_limit platform ports post_start pre_stop
privileged profiles provider pull_policy read_only restart runtime scale secrets security_opt shm_size stdin_open
stop_grace_period stop_signal storage_opt sysctls tmpfs tty ulimits use_api_socket user userns_mode uts volumes
volumes_from working_dir""".split())
COMMON_SLIPS = {"enviroment": "environment", "envirnoment": "environment", "env": "environment",
                "port": "ports", "volume": "volumes", "network": "networks", "depend_on": "depends_on",
                "depends-on": "depends_on", "dependson": "depends_on", "container-name": "container_name",
                "containername": "container_name", "restart_policy": "restart", "envfile": "env_file",
                "env-file": "env_file", "health_check": "healthcheck", "label": "labels", "commands": "command",
                "service": "services", "images": "image", "hostnames": "hostname", "workdir": "working_dir",
                "working-dir": "working_dir", "extra-hosts": "extra_hosts", "cap-add": "cap_add"}
RESTART_OK = re.compile(r"^(no|always|unless-stopped|on-failure(:\d+)?)$")
SEXAGESIMAL = re.compile(r"^[1-9][0-9_]*(:[0-5]?[0-9])+$")
VAR_RE = re.compile(r"(?<!\$)\$(?:\{([A-Za-z_][A-Za-z0-9_]*)((?::?[-?+])[^}]*)?\}|([A-Za-z_][A-Za-z0-9_]*))")
COMPOSE_NAMES = ("compose.yaml", "compose.yml", "docker-compose.yaml", "docker-compose.yml")


def _closest(word: str, options) -> str:
    import difflib
    if word.lower() in COMMON_SLIPS and COMMON_SLIPS[word.lower()] in options:
        return COMMON_SLIPS[word.lower()]
    m = difflib.get_close_matches(word.lower().replace("-", "_"), sorted(options), n=1, cutoff=0.72)
    return m[0] if m else ""


def _unquote(v: str) -> str:
    v = v.strip()
    if " #" in v and not v.startswith(("'", '"')):
        v = v.split(" #", 1)[0].rstrip()
    return v[1:-1] if len(v) >= 2 and v[0] == v[-1] and v[0] in "'\"" else v


def _env_value_end(lines: list[str], i: int) -> int:
    """The index of the last line of the value that starts on line i: a quoted value may go on over several lines (a
    key, a certificate). i itself when it doesn't, or when its quote is never closed."""
    v = lines[i].split("=", 1)[1].strip() if "=" in lines[i] else ""
    q = v[:1]
    if not q or q not in "'\"" or q in v[1:]:
        return i
    for j in range(i + 1, len(lines)):
        if q in lines[j]:
            # (NAME="… on that line: another value starts there, so the first one was never closed)
            again = re.match(rf"^\s*(export\s+)?[A-Za-z_][A-Za-z0-9_.-]*\s*=\s*{q}", lines[j])
            return i if again or not re.search(rf"{q}\s*(#.*)?$", lines[j]) else j
    return i


def _env_entries(text: str):
    """(1-based line, the line, ends on another line?) for every setting or stray line of a .env file."""
    lines, i = text.splitlines(), 0
    while i < len(lines):
        t = lines[i].strip()
        if not t or t.startswith("#"):
            i += 1
            continue
        end = _env_value_end(lines, i)
        yield i + 1, t, end > i
        i = end + 1


def parse_env_text(text: str) -> dict[str, int]:
    """KEY → 1-based line of a .env file."""
    keys: dict[str, int] = {}
    for n, t, _more in _env_entries(text):
        if "=" in t:
            k = t[7:] if t.startswith("export ") else t
            keys[k.split("=", 1)[0].strip()] = n
    return keys


def env_setting(text: str, key: str) -> str:
    """One setting's value in a .env file, '' when it isn't there (the last one wins, as compose reads it)."""
    n = parse_env_text(text).get(key)
    v = text.splitlines()[n - 1].split("=", 1)[1].strip() if n else ""
    quoted = re.match(r"""^(['"])(.*?)\1\s*(#.*)?$""", v)
    return quoted.group(2) if quoted else _unquote(v)


def _prob(sev, target, line, msg, hint="", fix=None) -> dict:
    return {"sev": sev, "target": target, "line": line, "msg": msg, "hint": hint, "fix": fix}


def lint_env(text: str) -> list[dict]:
    out, seen = [], {}
    for n, t, more in _env_entries(text):
        body = t[7:] if t.startswith("export ") else t
        if "=" not in body:
            out.append(_prob("❌", "env", n, f"'{t[:40]}' has no '=' — every line must be NAME=value.",
                             "Add =value, or put # in front to make it a comment."))
            continue
        k, v = body.split("=", 1)
        if k != k.strip() or v[:1] == " ":
            fixed = ("export " if t.startswith("export ") else "") + f"{k.strip()}={v.strip()}"
            out.append(_prob("⚠️", "env", n, f"Spaces around '=' in '{k.strip()}'.",
                             "Write NAME=value with no spaces, or they can end up in the name or the value.",
                             {"line": n - 1, "new": fixed}))
        k = k.strip()
        if not re.match(r"^[A-Za-z_][A-Za-z0-9_.-]*$", k):
            out.append(_prob("❌", "env", n, f"'{k}' isn't a valid variable name.",
                             "Use letters, digits and _ only, and don't start with a digit."))
        vs = v.strip()
        if not more and vs[:1] in "'\"" and (len(vs) < 2 or not vs.rstrip().endswith(vs[0])) and "#" not in vs[1:]:
            out.append(_prob("❌", "env", n, f"The value of {k} opens a {vs[0]} quote that's never closed.",
                             f"Add the closing {vs[0]} at the end of the line."))
        if k in seen:
            out.append(_prob("⚠️", "env", n, f"{k} is set twice (first on line {seen[k]}) — this one wins.",
                             "Delete the line you don't want."))
        seen[k] = n
    return out


def _key_tree(lines: list[str]):
    """(line index, indent, key, value, path, scope) for every 'key: value' line, skipping list items and block text.
    scope: the path with the list item a key is in — two items of a list may each have a source:."""
    stack: list[tuple[int, str | None, str]] = []      # (indent, key — None for a list item, its name in scope)
    block_indent = None
    out = []
    for i, raw in enumerate(lines):
        if not raw.strip() or raw.lstrip().startswith("#"):
            continue
        ind = len(raw) - len(raw.lstrip(" \t"))
        if block_indent is not None:
            if ind > block_indent:
                continue
            block_indent = None
        st = raw.strip()
        is_item = st.startswith("- ") or st == "-"
        while stack and (stack[-1][0] > ind if is_item and stack[-1][1] is not None else stack[-1][0] >= ind):
            stack.pop()      # a list may sit at the same indent as its key ("ports:" / "- 80:80")
        path, scope = [k for _, k, _s in stack if k is not None], [s for _, _k, s in stack]
        if is_item:
            stack.append((ind, None, f"- {i}"))
        if st.startswith("- "):
            out.append((i, ind, None, st[2:].strip(), path, scope))
            m = re.match(r"^-\s+([A-Za-z0-9_.\-]+)\s*:(\s|$)", st)
            if m and st.rstrip().endswith(("|", ">", "|-", ">-", "|+", ">+")):
                block_indent = ind
            continue
        if st == "-":
            continue
        m = re.match(r"^(['\"]?)([^'\"\s:#][^:#]*?)\1\s*:(\s+(.*))?$", st)
        if not m:
            continue
        key, val = m.group(2), (m.group(4) or "").strip()
        out.append((i, ind, key, val, path + [key], scope + [key]))
        stack.append((ind, key, key))
        if re.match(r"^[|>][-+0-9]*(\s+#.*)?$", val):
            block_indent = ind
    return out


def lint_compose(text: str, env_text: str = "", project_dir: str = "", engine: str = "docker",
                 rootless: bool = False, partial: bool = False) -> list[dict]:
    """partial: this is one of several files a stack is made of — what's missing here can be in another one."""
    out: list[dict] = []
    lines = text.splitlines()
    if not text.strip():
        return [_prob("❌", "compose", 0, "The compose file is empty.", "It needs at least a services: section.")]
    # tabs: the fix lines the row up with the line above it (the usual intent)
    prev_ind = 0
    for i, l in enumerate(list(lines)):
        lead = l[:len(l) - len(l.lstrip(" \t"))]
        if "\t" in lead:
            new = " " * max(prev_ind, len(lead.replace("\t", "  "))) + l.lstrip(" \t")
            out.append(_prob("❌", "compose", i + 1, "A tab is used for indenting — YAML only allows spaces.",
                             "🪄 Fix swaps it for spaces, lined up with the line above — check it's at the right "
                             "depth.", {"line": i, "new": new}))
            lines[i] = new          # the checks below look at the fixed-up line
        if l.strip() and not l.lstrip().startswith("#"):
            prev_ind = len(lines[i]) - len(lines[i].lstrip(" "))
    # exact syntax errors, when PyYAML is around
    try:
        import yaml  # type: ignore
    except Exception:  # noqa: BLE001
        yaml = None
    if yaml is not None and not any(p["fix"] for p in out):
        try:
            yaml.safe_load(text)
        except yaml.MarkedYAMLError as e:   # type: ignore[attr-defined]
            mk = e.problem_mark
            prob = (e.problem or str(e)).strip()
            hint = {"mapping values are not allowed here": "A ':' where YAML didn't expect one — this line is "
                    "probably indented more than it should be, or a value with ': ' in it needs \"quotes\".",
                    "could not find expected ':'": "A line is missing its ':' or is indented differently from the "
                    "lines around it.", "did not find expected key": "Indentation doesn't match the lines above — "
                    "line it up with its neighbours.", "did not find expected '-' indicator": "A list item ('- …') "
                    "is indented differently from the other items.", "found character that cannot start any token":
                    "Usually a tab or a stray character — use spaces, and quote values that start with @ or `.",
                    "found undefined alias": "An *alias is used that no &anchor defines.",
                    "found unexpected end of stream": "A quote or bracket opened and never closed."}
            h = next((v for k, v in hint.items() if k in prob), "Check the indentation and quotes around this line.")
            out.append(_prob("❌", "compose", (mk.line + 1) if mk else 0, f"YAML: {prob}", h))
        except Exception as e:  # noqa: BLE001
            out.append(_prob("❌", "compose", 0, f"YAML: {e}"))
    tree = _key_tree(lines)
    env_keys = parse_env_text(env_text)
    seen_paths: dict[tuple, int] = {}
    services: dict[str, dict] = {}
    top_vols, top_nets, cnames = set(), set(), {}
    # ("<<: *common" — YAML's merge — brings settings in from elsewhere in the file: there, nothing is called missing)
    merged: set[tuple] = {tuple(path[:-1]) for _i, _n, key, _v, path, _s in tree if key == "<<"}
    for i, ind, key, val, path, scope in tree:
        if key is None:
            continue
        tp = tuple(scope)
        if tp in seen_paths:
            out.append(_prob("❌", "compose", i + 1, f"'{'.'.join(path)}' is defined twice (also line "
                             f"{seen_paths[tp]}).", "Compose refuses duplicate keys — merge the two into one."))
        seen_paths[tp] = i + 1
        if key == "<<":
            continue
        if len(path) == 1:
            if key == "version":
                out.append(_prob("💡", "compose", i + 1, "'version:' is obsolete and ignored by Compose v2.",
                                 "🪄 Fix removes the line.", {"line": i, "new": None}))
            elif key not in COMPOSE_TOP and not key.startswith("x-"):
                if key in SERVICE_KEYS:
                    out.append(_prob("❌", "compose", i + 1, f"'{key}' is a service setting but sits at the top level.",
                                     "Indent it under the service it belongs to (same depth as that service's "
                                     "other settings)."))
                else:
                    sug = _closest(key, COMPOSE_TOP)
                    out.append(_prob("❌", "compose", i + 1, f"Unknown top-level section '{key}'.",
                                     f"Did you mean '{sug}'? (🪄 Fix renames it)" if sug else
                                     "Top level allows services, volumes, networks, configs, secrets, name, include "
                                     "and x-… extensions.", _rename_fix(lines, i, key, sug)))
        elif len(path) == 2 and path[0] == "services":
            if key in SERVICE_KEYS:
                out.append(_prob("⚠️", "compose", i + 1, f"'{key}' sits where a service name goes.",
                                 "If it's a setting, indent it under the service above it."))
            if val.startswith(("*", "{")):         # (app: *other, or all of it on one line: not looked into here)
                merged.add(("services", key))
            services[key] = {"line": i + 1, "keys": set(), "deps": [], "vols": [], "nets": [], "image": "",
                             "puid": False, "ind": None}
        elif len(path) == 2 and path[0] == "volumes":
            top_vols.add(key)
        elif len(path) == 2 and path[0] == "networks":
            top_nets.add(key)
        elif len(path) == 3 and path[0] == "services" and path[1] in services:
            svc = services[path[1]]
            svc["keys"].add(key)
            if svc["ind"] is None:
                svc["ind"] = ind
            if key == "image":
                svc["image"] = _unquote(val)
            if key not in SERVICE_KEYS and not key.startswith("x-"):
                sug = _closest(key, SERVICE_KEYS)
                out.append(_prob("❌", "compose", i + 1, f"'{key}' isn't a setting Compose knows (service {path[1]}).",
                                 f"Did you mean '{sug}'? (🪄 Fix renames it)" if sug else "Check the spelling.",
                                 _rename_fix(lines, i, key, sug)))
            v = _unquote(val)
            if key == "restart" and v and not RESTART_OK.match(v) and "$" not in v:
                out.append(_prob("❌", "compose", i + 1, f"restart: '{v}' isn't valid.",
                                 "Use no, always, unless-stopped or on-failure (or on-failure:5)."))
            if key == "image" and not val:
                pass
            if key == "container_name" and v:
                if v in cnames:
                    out.append(_prob("❌", "compose", i + 1, f"container_name '{v}' is also used by "
                                     f"{cnames[v]}.", "Each container needs its own name."))
                cnames[v] = path[1]
            if key == "depends_on" and val.startswith("["):
                svc["deps"] += [(_unquote(x), i + 1) for x in val.strip("[]").split(",") if x.strip()]
            if key == "env_file" and v and not v.startswith("[") and project_dir and "$" not in v:
                if not os.path.exists(os.path.join(project_dir, os.path.expanduser(v))):
                    out.append(_prob("⚠️", "compose", i + 1, f"env_file '{v}' doesn't exist.",
                                     "Create it, or fix the path (it's relative to the stack's folder)."))
        elif len(path) == 4 and path[0] == "services" and path[1] in services:
            svc = services[path[1]]
            if path[2] == "environment" and key in ("PUID", "PLEX_UID"):
                svc["puid"] = True
            if path[2] == "depends_on":
                svc["deps"].append((key, i + 1))
            elif path[2] == "networks":
                svc["nets"].append((key, i + 1))
            elif path[2] in ("environment", "labels") and val.lower() in ("true", "false"):
                out.append(_prob("❌", "compose", i + 1, f"{key}: {val} — Compose wants text here, not true/false.",
                                 f'Put it in quotes: {key}: "{val}" (🪄 Fix does it).',
                                 {"line": i, "new": lines[i].replace(f": {val}", f': "{val}"', 1)}))
    # list items
    for i, ind, key, val, path, _scope in tree:
        if key is not None or len(path) != 3 or path[0] != "services" or path[1] not in services:
            continue
        svc, item = services[path[1]], val
        if item.startswith("{") or re.match(r"^[A-Za-z_]+\s*:\s", item):
            continue        # long syntax — compose's own check covers it
        u = _unquote(item)
        if path[2] == "depends_on":
            svc["deps"].append((u, i + 1))
        elif path[2] == "networks":
            svc["nets"].append((u, i + 1))
        elif path[2] == "volumes":
            svc["vols"].append((u, i + 1))
        elif path[2] == "environment" and re.match(r"^(PUID|PLEX_UID)=", u):
            svc["puid"] = True
        elif path[2] == "ports" and item == u and SEXAGESIMAL.match(u):
            out.append(_prob("⚠️", "compose", i + 1, f"Port {u} without quotes can be read as a base-60 number.",
                             f'Quote it: - "{u}" (🪄 Fix does it).',
                             {"line": i, "new": lines[i].replace(f"- {u}", f'- "{u}"', 1)}))
        elif path[2] == "environment" and "=" not in u and not re.match(r"^[A-Za-z_][A-Za-z0-9_]*$", u):
            out.append(_prob("⚠️", "compose", i + 1, f"'{u[:40]}' — environment list items are NAME=value.",
                             "Or use NAME: value lines without the '-'."))
    partial = partial or ("include",) in seen_paths      # (what's included may hold the rest)
    names = set(services)
    for sname, svc in services.items():
        mixed = ("services", sname) in merged
        if not mixed and not partial and not ({"image", "build", "extends"} & svc["keys"]):
            out.append(_prob("❌", "compose", svc["line"], f"Service '{sname}' has neither image: nor build:.",
                             "Add image: name:tag (or build: ./folder) so Compose knows what to run."))
        for d, ln in svc["deps"]:
            if d not in names and "$" not in d and not partial and ("services",) not in merged:
                sug = _closest(d, names)
                out.append(_prob("❌", "compose", ln, f"{sname} depends on '{d}', which isn't a service here.",
                                 f"Did you mean '{sug}'?" if sug else "Fix the name or remove the line."))
        for n, ln in svc["nets"]:
            if n not in top_nets and n != "default" and "$" not in n and not partial and ("networks",) not in merged:
                out.append(_prob("❌", "compose", ln, f"Network '{n}' isn't declared.",
                                 f"Add it under a top-level networks: section ({n}: with external: true if it was "
                                 "made outside this file)."))
        for v, ln in svc["vols"]:
            src = v.split(":", 1)[0] if ":" in v else ""
            if src and not src.startswith(("/", ".", "~", "$")) and src not in top_vols:
                if partial or ("volumes",) in merged:
                    continue
                out.append(_prob("❌", "compose", ln, f"Named volume '{src}' isn't declared.",
                                 f"Add '{src}:' under a top-level volumes: section — or write ./{src} if you meant "
                                 "a folder next to the compose file."))
            elif src.startswith(("/", "~")) and project_dir and "$" not in src \
                    and not os.path.exists(os.path.expanduser(src)):
                out.append(_prob("💡", "compose", ln, f"{src} doesn't exist yet.",
                                 "Docker creates it (owned by root) when the container starts — create it yourself "
                                 "first if the container should own it."))
        # whose files: a service that writes into folders here as root → files your backups can't read
        binds = [v for v, _ln in svc["vols"] if v.startswith(("/", ".", "~"))
                 and not NOT_DATA_MOUNT.search(v.split(":", 1)[0])
                 and "ro" not in (v.split(":")[2].split(",") if v.count(":") >= 2 else [])]
        plan = run_as_you(svc["image"], engine, rootless, os.getuid(), os.getgid()) \
            if binds and svc["image"] and "$" not in svc["image"] else {"how": ""}
        has_puid = svc["puid"] or "PUID" in env_keys
        if plan["how"]:
            ind = " " * (svc["ind"] if svc["ind"] is not None else 4)
            if mixed or ("services", sname, "environment") in merged:
                pass            # (its user: or PUID may come with what's merged in)
            elif plan["how"] == "user" and not ({"user", "userns_mode"} & svc["keys"]) and not has_puid:
                ln = svc["line"] - 1
                out.append(_prob("💡", "compose", svc["line"], f"{sname} writes into your folders as root (no user: "
                                 "and no PUID) — a backup running as you can't read what it makes.",
                                 f'Add user: "{os.getuid()}:{os.getgid()}" (🪄 Fix does it); if it then won\'t '
                                 "start, the image needs root: take it out again.",
                                 # (ask: a choice — not every image starts that way — so never part of Fix All)
                                 {"line": ln, "new": lines[ln] + "\n" + "\n".join(run_as_compose_lines(plan, ind)),
                                  "ask": True}))
            elif (plan["how"] == "puid" and not has_puid) or \
                    (plan["how"] == "keepid-puid" and not ({"userns_mode", "user"} <= svc["keys"] and has_puid)):
                extra = [x.strip() for x in run_as_compose_lines(plan, ind)]
                out.append(_prob("💡", "compose", svc["line"], f"{sname} writes into your folders as "
                                 + ("a sub-id neither you nor root owns" if plan["how"] == "keepid-puid" else "root")
                                 + " — a backup running as you can't read what it makes.",
                                 (f"Add PUID={os.getuid()} and PGID={os.getgid()} to its environment" if not has_puid
                                  else "Keep its PUID") + (" and " + ", ".join(extra) if extra else "") + "."))
    if ("services",) not in seen_paths and not partial and not any(p["sev"] == "❌" and p["msg"].startswith("YAML") for p in out):
        out.append(_prob("❌", "compose", 0, "There's no services: section.", "Every compose file needs one."))
    # variables
    for i, l in enumerate(lines):
        if l.lstrip().startswith("#"):
            continue
        for m in VAR_RE.finditer(l.split(" #", 1)[0]):
            name, mod = m.group(1) or m.group(3), m.group(2) or ""
            if name in env_keys or name in os.environ:
                continue
            if mod.lstrip(":").startswith(("-", "+")):
                continue
            if mod.lstrip(":").startswith("?"):
                out.append(_prob("❌", "compose", i + 1, f"${{{name}}} is required but isn't set in .env.",
                                 f"Add {name}=… to the .env file."))
            else:
                out.append(_prob("⚠️", "compose", i + 1, f"${name} isn't set in .env — it'll be empty.",
                                 f"Add {name}=… to .env, or give a default: ${{{name}:-value}}."))
    order = {"❌": 0, "⚠️": 1, "💡": 2}
    return sorted(out, key=lambda p: (order[p["sev"]], p["line"]))


def _rename_fix(lines, i, key, sug):
    if not sug:
        return None
    return {"line": i, "new": re.sub(rf"^(\s*['\"]?){re.escape(key)}(['\"]?\s*:)", rf"\g<1>{sug}\g<2>", lines[i], 1)}


def apply_fix(text: str, fix: dict) -> str:
    lines = text.split("\n")
    if 0 <= fix["line"] < len(lines):
        if fix["new"] is None:
            del lines[fix["line"]]
        else:
            lines[fix["line"]] = fix["new"]
    return "\n".join(lines)


# (the names `docker compose` adds by itself, in its order: the first one found is read on top of the compose file)
OVERRIDE_NAMES = ("compose.override.yml", "compose.override.yaml", "docker-compose.override.yml",
                  "docker-compose.override.yaml")


def find_override_file(folder: str) -> str:
    return next((f for n in OVERRIDE_NAMES for f in [os.path.join(folder, n)] if os.path.isfile(f)), "")


def find_compose_file(folder: str) -> str:
    for n in COMPOSE_NAMES:
        f = os.path.join(folder, n)
        if os.path.isfile(f):
            return f
    return ""


NOT_UTF8 = "not UTF-8"


def read_text(path: str, strict: bool = False) -> tuple[str | None, str]:
    """(text, error). text is None when it can't be read even with sudo -n; '' when the file doesn't exist. strict (for
    a text that will be saved again): a byte that isn't UTF-8 is an error, never swapped for another character."""
    errors = "strict" if strict else "replace"
    try:
        with open(path, encoding="utf-8", errors=errors) as fh:
            return fh.read(), ""
    except UnicodeDecodeError:
        return None, NOT_UTF8
    except FileNotFoundError:
        return "", ""
    except PermissionError:
        r = subprocess.run(["sudo", "-n", "cat", path], capture_output=True)
        if r.returncode != 0:
            return None, "permission"
        try:
            return r.stdout.decode("utf-8", errors).replace("\r\n", "\n"), ""
        except UnicodeDecodeError:
            return None, NOT_UTF8
    except OSError as e:
        return None, e.strerror or str(e)


def write_text(path: str, text: str, private: bool = False) -> tuple[bool, str]:
    """Write a file in place (keeps its owner and mode); falls back to sudo -n for files owned by root."""
    existed = os.path.exists(path)
    try:
        if existed:
            # (written beside it first, then put into place: on a full disk the compose file itself was cut off)
            import shutil
            real = os.path.realpath(path)
            st = os.stat(real)
            part = f"{real}.bm-part"
            if st.st_uid != os.geteuid() or not os.access(os.path.dirname(real), os.W_OK):
                # (somebody else's file, or no new file can be made beside it: in place, so its owner stays)
                with open(real, "w", encoding="utf-8") as fh:
                    fh.write(text)
                return True, ""
            try:
                with open(part, "w", encoding="utf-8") as fh:
                    fh.write(text)
                    fh.flush()
                    os.fsync(fh.fileno())
                shutil.copymode(real, part)
                if st.st_gid != os.stat(part).st_gid:
                    os.chown(part, -1, st.st_gid)
                os.replace(part, real)
            except OSError:
                try:
                    os.unlink(part)
                except OSError:
                    pass
                raise
        else:
            fd = os.open(path, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600 if private else 0o644)
            with os.fdopen(fd, "w", encoding="utf-8") as fh:
                fh.write(text)
        return True, ""
    except PermissionError:
        import tempfile
        with tempfile.NamedTemporaryFile("w", delete=False, encoding="utf-8") as tmp:
            tmp.write(text)
        try:
            cmd = ["sudo", "-n", "cp", tmp.name, path] if existed else \
                ["sudo", "-n", "install", "-m", "600" if private else "644", tmp.name, path]
            r = subprocess.run(cmd, capture_output=True, text=True)
        finally:
            os.unlink(tmp.name)
        return r.returncode == 0, (r.stderr or r.stdout).strip()
    except OSError as e:
        return False, e.strerror or str(e)


def history_dir(engine: str, stack: str):
    return bm.CONFIG_DIR / "compose-history" / engine / re.sub(r"[^A-Za-z0-9_.-]", "_", stack)


def save_history(engine: str, stack: str, path: str, text: str, keep: int = 15, key: str = "") -> None:
    """Keep the version of a file before it's saved over (key: its name among the stack's kept versions, if not its own name)."""
    if not text:
        return
    d = history_dir(engine, stack)
    try:
        d.mkdir(parents=True, exist_ok=True)
        os.chmod(d, 0o700)
        base = key or os.path.basename(path)
        f = d / f"{base}.{time.strftime('%Y-%m-%d_%H%M%S')}"
        f.write_text(text, encoding="utf-8")
        os.chmod(f, 0o600)
        olds = sorted(d.glob(f"{base}.*"))
        for o in olds[:-keep]:
            o.unlink(missing_ok=True)
        if hasattr(bm, "log_activity"):
            bm.log_activity(f"Compose ({engine})", f"{stack}: {base} edited", path,
                            [{"type": "file", "path": str(f)}])
    except OSError:
        pass


# ---------------------------------------------------------------------------------------------------------------
# a stack's other settings files: what its containers have mounted from inside its folder (owner, 2026-12-22: Pangolin
# keeps config/config.yml and Traefik's files beside its compose file)
SETTINGS_SKIP_DIRS = {"db", "database", "logs", "log", "cache", ".cache", ".git", "node_modules", "__pycache__", "tmp"}
SETTINGS_SKIP_ENDS = (".db", ".db-wal", ".db-shm", ".sqlite", ".sqlite3", ".sqlite-wal", ".sqlite-shm", ".log", ".gz",
                      ".zip", ".tar", ".bak", ".pid", ".sock", ".lock")
SETTINGS_LOCKED = (("acme.json", "certificates and their private keys (Let's Encrypt)"),
                   (".key", "a private key"), (".pem", "a key or certificate"), (".p12", "a key bundle"),
                   (".pfx", "a key bundle"))
SETTINGS_MAX_BYTES = 256 * 1024


def settings_locked(path: str) -> str:
    """Why a file is shown but never opened here ("" = it may be)."""
    n = os.path.basename(path).lower()
    return next((why for end, why in SETTINGS_LOCKED if n == end or (end.startswith(".") and n.endswith(end))), "")


def _settings_text_file(path: str) -> bool:
    """A small text file (not a database, log, archive or picture)."""
    if os.path.basename(path).lower().endswith(SETTINGS_SKIP_ENDS) or os.path.islink(path):
        return False
    try:
        if not os.path.isfile(path) or os.path.getsize(path) > SETTINGS_MAX_BYTES:
            return False
        with open(path, "rb") as fh:
            head = fh.read(4096)
    except PermissionError:
        return True              # (root's own file: read with sudo when it's opened)
    except OSError:
        return False
    return b"\0" not in head


def stack_settings_files(stack_dir: str, binds: list[tuple[str, str]], skip: set[str] | None = None,
                         most: int = 300) -> list[dict]:
    """The settings files a stack's containers use from inside its folder. binds: (service, host path) of each bind
    mount; none known (the stack is down) = the folder itself, used by no one in particular. Each file: path, rel (to
    the folder), services (that have it mounted), single (mounted as the file itself), locked (why it isn't opened).
    Databases, logs and big or binary files are left out; compose files and .env (skip) too: they have their editor."""
    top = os.path.realpath(stack_dir or "/nonexistent").rstrip("/")
    if not stack_dir or not os.path.isdir(top):
        return []
    skip = {os.path.realpath(x) for x in (skip or set())}
    found: dict[str, dict] = {}

    def add(real: str, svc: str, single: bool) -> None:
        if real in skip or not (real.startswith(top + "/")) or not (settings_locked(real) or _settings_text_file(real)):
            return
        e = found.setdefault(real, {"path": real, "rel": os.path.relpath(real, top), "services": [], "single": False,
                                    "locked": settings_locked(real)})
        if svc and svc not in e["services"]:
            e["services"].append(svc)
        e["single"] = e["single"] or single

    for svc, src in (binds or [("", top)]):
        real = os.path.realpath(src)
        if not (real == top or real.startswith(top + "/")):
            continue                      # (outside the stack's folder: not this editor's to change)
        if os.path.isfile(real):
            add(real, svc, True)
            continue
        for root, dirs, files in os.walk(real):
            depth = os.path.relpath(root, real).count(os.sep)
            dirs[:] = sorted(d for d in dirs if d.lower() not in SETTINGS_SKIP_DIRS and depth < 4 and
                             not os.path.islink(os.path.join(root, d)))
            for f in sorted(files):
                if len(found) >= most:
                    break
                add(os.path.join(root, f), svc, False)
    return sorted(found.values(), key=lambda e: (e["rel"].count("/"), e["rel"]))


def settings_check(path: str, text: str) -> tuple[str, str]:
    """("ok" | "bad" | "unchecked", what was found) for a settings file's text: YAML, JSON and TOML are read as such."""
    n = path.lower()
    if n.endswith((".yml", ".yaml")):
        try:
            import yaml  # type: ignore
        except Exception:  # noqa: BLE001
            tab = next((i + 1 for i, l in enumerate(text.splitlines()) if l[:len(l) - len(l.lstrip())].count("\t")), 0)
            return ("bad", f"line {tab}: a tab is used for indenting — YAML only allows spaces.") if tab else \
                ("unchecked", "Not checked: Python's YAML reader isn't installed (package python3-yaml).")
        try:
            list(yaml.safe_load_all(text))
            return "ok", "✅ The YAML reads without errors."
        except yaml.MarkedYAMLError as e:   # type: ignore[attr-defined]
            mk = e.problem_mark
            return "bad", (f"line {mk.line + 1}: " if mk else "") + (e.problem or str(e)).strip()
        except Exception as e:  # noqa: BLE001
            return "bad", str(e).strip()
    if n.endswith(".json"):
        try:
            json.loads(text or "null")
            return "ok", "✅ The JSON reads without errors."
        except ValueError as e:
            return "bad", str(e)
    if n.endswith(".toml"):
        try:
            import tomllib
        except ImportError:
            return "unchecked", "Not checked: needs Python 3.11 or newer."
        try:
            tomllib.loads(text)
            return "ok", "✅ The TOML reads without errors."
        except ValueError as e:
            return "bad", str(e)
    return "unchecked", "A plain text file: not checked."


def settings_history_key(rel: str) -> str:
    """Its name among the stack's kept versions: the path inside the folder, so two config.yml never mix."""
    return "files__" + re.sub(r"[^A-Za-z0-9_.-]", "_", rel.replace("/", "__"))


# ---------------------------------------------------------------------------------------------------------------
# the side-by-side compose + .env editor
class ComposeEditor(bm.ModalScreen):
    DEFAULT_CSS = """
    ComposeEditor { align: center middle; }
    #ce-box { width: 98%; height: 96%; border: round $accent; background: $surface; padding: 0 1; }
    #ce-panes { height: 1fr; }
    .ce-pane { width: 1fr; height: 1fr; }
    #ce-compose, #ce-env { height: 1fr; }
    #ce-problems { height: 8; }
    #ce-buttons { height: auto; }
    #ce-buttons Button { margin-right: 1; }
    """
    BINDINGS = [bm.Binding("escape", "close", "Close"), bm.Binding("ctrl+s", "save", "Save")]

    def __init__(self, page, stack: dict, compose_path: str, compose_text: str, env_path: str, env_text: str,
                 other_files: list[str]):
        super().__init__()
        self.page, self.stack = page, stack
        self.cpath, self.epath, self.others = compose_path, env_path, other_files
        self.orig_c, self.orig_e = compose_text, env_text
        self.problems: list[dict] = []
        self._timer = None

    def _area(self, text: str, wid: str, yaml_lang: bool):
        TA = bm.TextArea
        import importlib.util
        lang = "yaml" if yaml_lang and importlib.util.find_spec("tree_sitter_yaml") else None  # colours, if installed
        try:
            if hasattr(TA, "code_editor"):
                ta = TA.code_editor(text, language=lang, id=wid)
                ta.indent_width = 2          # Tab inserts 2 spaces — never a tab character
                return ta
        except Exception:  # noqa: BLE001
            pass
        try:
            return TA(text, id=wid, show_line_numbers=True)
        except TypeError:
            return TA(text, id=wid)

    def compose(self):
        L, B, H, V = bm.Label, bm.Button, bm.Horizontal, bm.Vertical
        with bm.Container(id="ce-box"):
            yield L(f"📝 {self.stack['name']} — compose & .env  [dim](Ctrl+S saves · Esc closes)[/dim]",
                    classes="modal-title")
            with H(id="ce-panes"):
                with V(classes="ce-pane"):
                    yield L(f"📄 {self.cpath}")
                    yield self._area(self.orig_c, "ce-compose", True)
                with V(classes="ce-pane"):
                    yield L(f"🔑 {self.epath}" + ("" if os.path.exists(self.epath) else "  [dim](doesn't exist yet — "
                                                                                          "type to create it)[/dim]"))
                    yield self._area(self.orig_e, "ce-env", False)
            yield L("Checks — Enter on one jumps to its line", id="ce-sum", classes="section-header")
            t = bm.DataTable(id="ce-problems")
            t.add_columns("", "File", "Line", "Problem", "Suggestion")
            t.cursor_type = "row"
            yield t
            with H(id="ce-buttons"):
                yield B("✔ Check with compose", id="ce-check")
                yield B("🪄 Fix Selected", id="ce-fix")
                yield B("🪄 Fix All Simple Ones", id="ce-fixall")
                yield B("💾 Save", variant="success", id="ce-save")
                yield B("💾 Save & Apply (up -d)", variant="primary", id="ce-apply")
                yield B("🕘 Earlier Versions…", id="ce-hist")
                yield B("📂 Other Files…", id="ce-other")
                yield B("Close", id="ce-close")

    def on_mount(self) -> None:
        self._lint()

    def _texts(self) -> tuple[str, str]:
        return (self.query_one("#ce-compose", bm.TextArea).text, self.query_one("#ce-env", bm.TextArea).text)

    def on_text_area_changed(self, event) -> None:
        if self._timer is not None:
            self._timer.stop()
        self._timer = self.set_timer(0.6, self._lint)

    def _lint(self) -> None:
        c, e = self._texts()
        eng = getattr(self.page, "eng", None)
        self.problems = lint_compose(c, e, self.stack.get("dir", ""), getattr(eng, "name", "docker"),
                                     getattr(eng, "rootless", False), len(self.others) > 1) + lint_env(e)
        t = self.query_one("#ce-problems", bm.DataTable)
        t.clear()
        for p in self.problems:
            t.add_row(p["sev"], "compose" if p["target"] == "compose" else ".env", str(p["line"] or ""),
                      p["msg"], (p["hint"] + (" 🪄" if p["fix"] and "🪄" not in p["hint"] else ""))[:140])
        errs = sum(p["sev"] == "❌" for p in self.problems)
        warns = sum(p["sev"] == "⚠️" for p in self.problems)
        changed = (c, e) != (self.orig_c, self.orig_e)
        self.query_one("#ce-sum", bm.Label).update(
            ("✅ No problems found" if not self.problems else f"Checks: ❌ {errs} error(s) · ⚠️ {warns} warning(s) · "
             f"💡 {len(self.problems) - errs - warns} tip(s) — Enter on one jumps to its line")
            + ("  ·  [bold]unsaved changes[/bold]" if changed else ""))

    def on_data_table_row_selected(self, event) -> None:
        event.stop()
        r = event.cursor_row
        if 0 <= r < len(self.problems) and self.problems[r]["line"]:
            p = self.problems[r]
            ta = self.query_one("#ce-compose" if p["target"] == "compose" else "#ce-env", bm.TextArea)
            ta.focus()
            try:
                ta.move_cursor((p["line"] - 1, 0))
                ta.scroll_cursor_visible(center=True)
            except Exception:  # noqa: BLE001
                pass

    def _apply_fixes(self, probs: list[dict]) -> int:
        done = 0
        for target in ("compose", "env"):
            ta = self.query_one("#ce-compose" if target == "compose" else "#ce-env", bm.TextArea)
            text = ta.text
            # bottom-up, so earlier line numbers stay right when a line is removed
            for p in sorted([p for p in probs if p["fix"] and p["target"] == target],
                            key=lambda p: -p["fix"]["line"]):
                text = apply_fix(text, p["fix"])
                done += 1
            if text != ta.text:
                ta.load_text(text) if hasattr(ta, "load_text") else setattr(ta, "text", text)
        self._lint()
        return done

    def on_button_pressed(self, event) -> None:
        event.stop()
        bid = event.button.id
        if bid == "ce-close":
            self.action_close()
        elif bid == "ce-check":
            self._compose_check(None)
        elif bid == "ce-fix":
            r = self.query_one("#ce-problems", bm.DataTable).cursor_row
            if r is None or not (0 <= r < len(self.problems)) or not self.problems[r]["fix"]:
                self.app.notify("Pick a problem marked 🪄 — the others need a decision from you.", timeout=6)
            else:
                self._apply_fixes([self.problems[r]])
        elif bid == "ce-fixall":
            ask = sum(bool(p["fix"] and p["fix"].get("ask")) for p in self.problems)
            n = self._apply_fixes([p for p in self.problems if p["fix"] and not p["fix"].get("ask")])
            self.app.notify((f"🪄 Fixed {n} thing(s)." if n else "Nothing here has a safe automatic fix.") +
                            (f" {ask} tip(s) left for you to decide: pick one and press 🪄 Fix Selected." if ask else ""),
                            timeout=8 if ask else 5)
        elif bid in ("ce-save", "ce-apply"):
            self._save(apply=bid == "ce-apply")
        elif bid == "ce-hist":
            self._history()
        elif bid == "ce-other":
            # (opened over this editor: what's typed here stays until this one is closed)
            self.page.other_files(self.stack)

    def action_save(self) -> None:
        self._save(False)

    def action_close(self) -> None:
        if self._texts() != (self.orig_c, self.orig_e):
            self.app._confirm("Close without saving?", "Your changes to the compose file / .env will be lost.",
                              "Discard Changes", lambda: self.dismiss(None), "warning")
        else:
            self.dismiss(None)

    # -- the real check: compose itself reads the edited text (from private temp copies)
    def _compose_check(self, then) -> None:
        eng = self.page.eng
        if not eng.compose:
            if then:
                then(True, "")
            else:
                self.app._result("Compose check", False, "Compose isn't installed, so only the built-in checks ran.")
            return
        c, e = self._texts()

        def work() -> None:
            import tempfile
            d = tempfile.mkdtemp(prefix="bm-compose-")
            try:
                os.chmod(d, 0o700)
                cf, ef = os.path.join(d, os.path.basename(self.cpath) or "compose.yaml"), os.path.join(d, ".env")
                with open(cf, "w", encoding="utf-8") as fh:
                    fh.write(c)
                with open(ef, "w", encoding="utf-8") as fh:
                    fh.write(e)
                pod = any(os.path.basename(c) == "podman-compose" for c in eng.compose)
                cmd = list(eng.compose) + ["-p", self.stack["name"]]
                if self.stack.get("dir") and not pod:      # (podman-compose has no such option: run from the folder)
                    cmd += ["--project-directory", self.stack["dir"]]
                for f in self.others:
                    cmd += ["-f", cf if f == self.cpath else f]
                if self.cpath not in self.others:
                    cmd += ["-f", cf]
                cmd += ["--env-file", ef, "config"] + (["--quiet"] if eng.name == "docker" else [])
                try:
                    r = subprocess.run(cmd, capture_output=True, text=True, timeout=60,
                                       cwd=self.stack["dir"] if pod and os.path.isdir(self.stack.get("dir") or "") else None)
                    ok, msg = r.returncode == 0, (r.stderr or "").strip() if r.returncode == 0 else \
                        ((r.stderr or "") + (r.stdout or "")).strip()
                except subprocess.TimeoutExpired:
                    ok, msg = False, "compose config timed out"
                msg = msg.replace(cf, os.path.basename(self.cpath)).replace(d + "/", "")
            finally:
                shutil.rmtree(d, ignore_errors=True)
            self.app.call_from_thread(self._checked, ok, msg, then)
        self.app.run_worker(work, thread=True, group="ce-check")

    def _checked(self, ok: bool, msg: str, then) -> None:
        if then:
            then(ok, msg)
            return
        if ok:
            self.app._result("✔ Compose check", True, f"{self.page.eng.name} compose reads the file without errors."
                             + (f"\n\nIt mentioned:\n{msg[-2000:]}" if msg else ""))
        else:
            self.app._result("✔ Compose check", False, f"{self.page.eng.name} compose refuses the file:\n\n"
                             f"{msg[-3000:]}\n\n" + _explain_compose_error(msg))

    # -- saving
    def _save(self, apply: bool) -> None:
        self._lint()
        errs = [p for p in self.problems if p["sev"] == "❌"]

        def after_check(ok: bool, msg: str) -> None:
            if not ok:
                self.app._confirm("⚠️ Compose refuses this file", f"{msg[-1500:]}\n\n{_explain_compose_error(msg)}\n\n"
                                  "Saving it anyway means the stack won't start until it's fixed.",
                                  "Save Anyway", lambda: self._write(False), "warning")
            elif errs and not self.page.eng.compose:
                self.app._confirm("⚠️ Problems found", f"{len(errs)} problem(s) marked ❌ will probably stop the stack "
                                  "from starting. Save anyway?", "Save Anyway", lambda: self._write(False), "warning")
            else:
                self._write(apply)
        self.app.set_status("✔ Checking the compose file before saving…")
        self._compose_check(after_check)

    def _write(self, apply: bool) -> None:
        c, e = self._texts()
        eng, name = self.page.eng.name, self.stack["name"]
        wrote, errs = [], []
        for path, new, old, private in ((self.cpath, c, self.orig_c, False), (self.epath, e, self.orig_e, True)):
            if new == old or (path == self.epath and not new.strip() and not os.path.exists(path)):
                continue
            save_history(eng, name, path, old)
            ok, err = write_text(path, new, private)
            if not ok and ("password" in err.lower() or "sudo" in err.lower()):
                if self.app._prime_sudo():
                    ok, err = write_text(path, new, private)
            (wrote if ok else errs).append(path if ok else f"{path}: {err}")
        if errs:
            self.app._result("💾 Save", False, "Couldn't save:\n" + "\n".join(errs))
            return
        self.orig_c, self.orig_e = c, e
        self._lint()
        hist = history_dir(eng, name)
        note = ("Saved:\n" + "\n".join(f"  • {w}" for w in wrote) if wrote else "Nothing had changed.") + \
               (f"\n\nThe previous version is kept in {hist} (🕘 Earlier Versions brings it back)." if wrote else "")
        if apply:
            self.dismiss(None)
            self.page._managed(self.stack, "Apply the changes", lambda: self.page._up(
                self.stack, f"▶ {name}: applying the changes", "up", "-d", "--remove-orphans"))
        else:
            self.app._result("💾 Save", True, note + "\n\nThe running containers use the old settings until you "
                             "▶ Up the stack (or use Save & Apply).")

    def _history(self) -> None:
        d = history_dir(self.page.eng.name, self.stack["name"])
        # (only the versions of the two files open here: a stack's other file — compose.override.yaml — loaded into this editor
        # would be saved over compose.yaml)
        mine = (os.path.basename(self.cpath), os.path.basename(self.epath))
        files = sorted((f for f in d.glob("*") if f.name.rsplit(".", 1)[0] in mine), reverse=True) if d.exists() else []
        if not files:
            self.app._result("🕘 Earlier versions", True, "No earlier versions of these files yet — one is kept every time you save.")
            return
        opts = [(f"{f.name.rsplit('.', 1)[0]} — saved before {f.name.rsplit('.', 1)[-1].replace('_', ' ')}", str(f))
                for f in files[:40]]

        def go(v) -> None:
            if not v:
                return
            f = v["f"]
            text = open(f, encoding="utf-8", errors="replace").read()
            is_env = os.path.basename(f).rsplit(".", 1)[0] == os.path.basename(self.epath)
            ta = self.query_one("#ce-env" if is_env else "#ce-compose", bm.TextArea)
            ta.load_text(text) if hasattr(ta, "load_text") else setattr(ta, "text", text)
            self._lint()
            self.app.notify("Loaded into the editor — 💾 Save to keep it.", timeout=6)
        self.app.push_screen(bm.FormModal("🕘 Earlier versions", [
            {"kind": "note", "value": "Loads the version into the editor (nothing is saved until you press 💾 Save)."},
            {"kind": "select", "id": "f", "label": "Version:", "options": opts, "value": opts[0][1]}],
            "Load", "primary"), go)



class StackFileEditor(bm.ModalScreen):
    """One of a stack's other settings files (config/config.yml, Traefik's files…): checked before it's saved, the
    version before kept, and only the containers that have it mounted restarted."""
    DEFAULT_CSS = """
    StackFileEditor { align: center middle; }
    #sf-box { width: 98%; height: 96%; border: round $accent; background: $surface; padding: 0 1; }
    #sf-text { height: 1fr; }
    #sf-buttons { height: auto; }
    #sf-buttons Button { margin-right: 1; }
    """
    BINDINGS = [bm.Binding("escape", "close", "Close"), bm.Binding("ctrl+s", "save", "Save")]

    def __init__(self, page, stack: dict, entry: dict, text: str):
        super().__init__()
        self.page, self.stack, self.entry, self.orig = page, stack, entry, text

    def compose(self):
        L, B = bm.Label, bm.Button
        e, svcs = self.entry, self.entry["services"]
        with bm.Container(id="sf-box"):
            yield L(f"📝 {self.stack['name']} — {e['rel']}  [dim](Ctrl+S saves · Esc closes)[/dim]", classes="modal-title")
            yield L(f"📄 {e['path']}" + (f"  ·  used by: {', '.join(svcs)}" if svcs else ""))
            yield ComposeEditor._area(self, self.orig, "sf-text", e["path"].lower().endswith((".yml", ".yaml")))
            yield L("", id="sf-check")
            with bm.Horizontal(id="sf-buttons"):
                yield B("✔ Check", id="sf-check-btn")
                yield B("💾 Save", variant="success", id="sf-save")
                if svcs:
                    yield B(f"💾 Save & 🔄 Restart {', '.join(svcs)}"[:60], variant="primary", id="sf-restart")
                yield B("🕘 Earlier Versions…", id="sf-hist")
                yield B("📂 Other File…", id="sf-other")
                yield B("Close", id="sf-close")

    def on_mount(self) -> None:
        self._check()

    def _text(self) -> str:
        return self.query_one("#sf-text", bm.TextArea).text

    def _check(self) -> tuple[str, str]:
        state, msg = settings_check(self.entry["path"], self._text())
        self.query_one("#sf-check", bm.Label).update(("❌ " if state == "bad" else "") + msg.replace("[", "\\[") +
                                                     ("  ·  [bold]unsaved changes[/bold]" if self._text() != self.orig else ""))
        return state, msg

    def on_text_area_changed(self, event) -> None:
        self._check()

    def on_button_pressed(self, event) -> None:
        event.stop()
        bid = event.button.id
        if bid == "sf-close":
            self.action_close()
        elif bid == "sf-check-btn":
            self._check()
        elif bid in ("sf-save", "sf-restart"):
            self._save(restart=bid == "sf-restart")
        elif bid == "sf-hist":
            self._history()
        elif bid == "sf-other":
            self._leave(lambda: self.page.other_files(self.stack, self.entry["rel"]))

    def action_save(self) -> None:
        self._save(False)

    def action_close(self) -> None:
        self._leave(None)

    def _leave(self, then) -> None:
        """Close (and then open another file): unsaved changes are asked about first."""
        def go() -> None:
            self.dismiss(None)
            if then:
                then()
        if self._text() != self.orig:
            self.app._confirm("Leave without saving?", f"Your changes to {self.entry['rel']} will be lost.",
                              "Discard Changes", go, "warning")
        else:
            go()

    def _save(self, restart: bool) -> None:
        state, msg = self._check()
        if state == "bad":
            self.app._confirm(f"⚠️ {self.entry['rel']} doesn't read", f"{msg}\n\nThe program that uses it will probably "
                              "refuse it, or stop at its next start. Save it anyway?", "Save Anyway",
                              lambda: self._write(False), "warning")
            return
        self._write(restart)

    def _write(self, restart: bool) -> None:
        new, e = self._text(), self.entry
        if new == self.orig:
            if restart:
                self._restart()
            else:
                self.app._result("💾 Save", True, "Nothing had changed.")
            return
        eng, name = self.page.eng.name, self.stack["name"]
        save_history(eng, name, e["path"], self.orig, key=settings_history_key(e["rel"]))
        ok, err = write_text(e["path"], new)
        if not ok and ("password" in err.lower() or "sudo" in err.lower()) and self.app._prime_sudo():
            ok, err = write_text(e["path"], new)
        if not ok:
            self.app._result("💾 Save", False, f"Couldn't save {e['path']}: {err}")
            return
        self.orig = new
        self._check()
        if restart:
            self._restart()
            return
        who = ", ".join(e["services"])
        self.app._result("💾 Save", True, f"Saved {e['path']}.\n\nThe version before is kept (🕘 Earlier Versions brings "
                         "it back).\n\n" + (f"{who} use the new settings after a restart (💾 Save & 🔄 Restart)" + (
                                            ": the file is mounted on its own, so they don't see the new one before." if e["single"]
                                            else ", unless they read the file again by themselves.") if who else
                                            "The stack uses the new settings the next time it starts."))

    def _restart(self) -> None:
        svcs, s = self.entry["services"], self.stack
        if not s.get("running"):
            self.app._result("🔄 Restart", True, f"Saved. {s['name']} isn't running: it uses the new settings when it's "
                             "started (▶ Up).")
            return
        self.dismiss(None)
        self.page._managed(s, "Restart", lambda: self.page._stack_cmd(
            s, f"🔄 {s['name']}: restarting {', '.join(svcs)}", "restart", *svcs))

    def _history(self) -> None:
        d = history_dir(self.page.eng.name, self.stack["name"])
        key = settings_history_key(self.entry["rel"])
        files = sorted((f for f in d.glob(key + ".*") if f.name.rsplit(".", 1)[0] == key), reverse=True) if d.exists() else []
        if not files:
            self.app._result("🕘 Earlier versions", True, "No earlier versions of this file yet — one is kept every time you save.")
            return
        opts = [(f"saved before {f.name.rsplit('.', 1)[-1].replace('_', ' ')}", str(f)) for f in files[:40]]

        def go(v) -> None:
            if not v:
                return
            ta = self.query_one("#sf-text", bm.TextArea)
            text = open(v["f"], encoding="utf-8", errors="replace").read()
            ta.load_text(text) if hasattr(ta, "load_text") else setattr(ta, "text", text)
            self._check()
            self.app.notify("Loaded into the editor — 💾 Save to keep it.", timeout=6)
        self.app.push_screen(bm.FormModal(f"🕘 Earlier versions of {self.entry['rel']}", [
            {"kind": "note", "value": "Loads the version into the editor (nothing is saved until you press 💾 Save)."},
            {"kind": "select", "id": "f", "label": "Version:", "options": opts, "value": opts[0][1]}],
            "Load", "primary"), go)

def _explain_compose_error(msg: str) -> str:
    m = msg.lower()
    tips = [("additional property", "A setting name compose doesn't know — check its spelling and indentation."),
            ("must be a string, number", "A value like true/false/yes needs \"quotes\"."),
            ("refers to undefined volume", "Declare the volume under a top-level volumes: section."),
            ("refers to undefined network", "Declare the network under a top-level networks: section."),
            ("mapping key", "A key appears twice in the same block — keep only one."),
            ("did not find expected", "Indentation doesn't line up — use spaces, and indent child settings evenly."),
            ("found character that cannot start", "Probably a tab used for indenting — use spaces."),
            ("variable is not set", "Add the variable to .env (or give it a default ${NAME:-value}).")]
    t = [v for k, v in tips if k in m]
    return ("💡 " + " ".join(t)) if t else ""


class Page:
    def __init__(self, app, view_id: str, engine_name: str):
        self.app, self.view, self.eng = app, view_id, Engine(engine_name)
        self.p = f"cm-{engine_name}"            # widget id prefix
        self.ready = False
        self.containers: list[dict] = []
        self.stacks: list[dict] = []
        self.images: list[dict] = []
        self.volumes: list[dict] = []
        self.networks: list[dict] = []
        self.updates: set[str] = set()          # container names whose image has a newer pull
        self._busy = False
        self._unread: list[str] = []            # lists that couldn't be read at the last look
        self._last = -60.0             # (time.monotonic: a clock change never stops the refreshing)

    # -- building
    def mount(self) -> None:
        B, L, H, D = bm.Button, bm.Label, bm.Horizontal, bm.DataTable
        body = self.app.query_one(f"#{self.view}-body")
        body.remove_children()
        p = self.p
        cols = {"ct": ("", "Container", "Image", "State", "Ports", "CPU", "Memory", "Stack"),
                "st": ("", "Stack", "Running", "Folder"),
                "im": ("Image", "ID", "Size", "Created", "Used by"),
                "vo": ("Volume", "Driver", "In use"),
                "nw": ("Network", "Driver", "Subnet", "Containers")}
        tables = {}
        for k, c in cols.items():   # columns are set before mounting
            t = tables[k] = D(id=f"{p}-{k}")
            t.add_columns(*c)
            t.cursor_type = "row"
        body.mount(
            L(f"⏳ Connecting to {self.eng.name}…", id=f"{p}-status", classes="hint"),
            H(B("☰ Actions…", variant="primary", id=f"{p}-actions"),
              B("🔄 Refresh", id=f"{p}-refresh"), B("⬆ Check for Newer Images…", id=f"{p}-updates"),
              B("🧹 Clean Up…", variant="warning", id=f"{p}-cleanup"),
              B("📈 Live Resource Use", id=f"{p}-stats"), classes="toolbar"),
            L("📦 Containers — Enter on one for its actions", id=f"{p}-ct-label", classes="section-header"),
            tables["ct"],
            L("🧩 Compose stacks — Enter on one to edit, back up, start or stop it", id=f"{p}-st-label",
              classes="section-header"),
            H(B("📂 Open a Compose Folder…", id=f"{p}-openf"), B("➕ New Stack…", id=f"{p}-newst"),
              B("💾 Back Up Compose Files…", variant="success", id=f"{p}-bkall"),
              B("↩ Bring Back a Removed Stack…", id=f"{p}-trash"), classes="toolbar"),
            tables["st"],
            L("🖼 Images", id=f"{p}-im-label", classes="section-header"),
            tables["im"],
            L("💾 Volumes", id=f"{p}-vo-label", classes="section-header"),
            tables["vo"],
            L("🌐 Networks", id=f"{p}-nw-label", classes="section-header"),
            tables["nw"],
        )
        mb = self.app.module_buttons = getattr(self.app, "module_buttons", {})
        mb[f"{p}-refresh"] = lambda: self.refresh(force=True)
        mb[f"{p}-updates"] = self.check_updates
        mb[f"{p}-cleanup"] = self.cleanup
        mb[f"{p}-stats"] = self.live_stats
        mb[f"{p}-openf"] = self.open_folder
        mb[f"{p}-actions"] = self.actions_menu
        mb[f"{p}-trash"] = lambda: self.app._trash_open({"stack"})
        mb[f"{p}-newst"] = self.new_stack
        mb[f"{p}-bkall"] = self.backup_all
        rm = self.app.module_row_menus = getattr(self.app, "module_row_menus", {})
        rm[f"{p}-ct"] = self.container_menu
        rm[f"{p}-st"] = self.stack_menu
        rm[f"{p}-im"] = self.image_menu
        rm[f"{p}-vo"] = self.volume_menu
        rm[f"{p}-nw"] = self.network_menu
        self.app.set_interval(15.0, lambda: self.refresh() if self.app.current_view == self.view else None)

    # -- data
    def refresh(self, force: bool = False) -> None:
        if self._busy or (not force and time.monotonic() - self._last < 5):
            return
        self._busy = True
        self.app.run_worker(lambda: self._load(force), thread=True, group=f"{self.p}-load")

    def _load(self, ask: bool = False) -> None:
        """ask: someone opened the page or pressed 🔄 Refresh (sudo's password may be asked for)."""
        try:
            if not self.ready:
                self.ready = self.eng.detect(self.app, ask)
            cs = self.eng.containers() if self.ready else None
            if self.ready and cs is None and ask:
                # (it answered before: sudo's password time ran out, or its service restarted — looked at anew, once)
                self.ready = self.eng.detect(self.app, ask)
                cs = self.eng.containers() if self.ready else None
            if cs is None:
                if self.ready:
                    self.ready, self.eng.problem = False, f"{self.eng.name} doesn't answer ({self.eng.failed})."
                self.app.call_from_thread(self._show_problem)
                return
            stats = self.eng.stats() if any(c["state"] == "running" for c in cs) else {}
            for c in cs:
                c["cpu"], c["mem"] = stats.get(c["name"], ("", ""))
            ims, vols, nets = self.eng.images(), self.eng.volumes(), self.eng.networks()
            # (a list that couldn't be read: what was shown before stays, and it's said)
            self._unread = [w for w, x in (("images", ims), ("volumes", vols), ("networks", nets)) if x is None]
            self.networks = self.networks if nets is None else nets
            # (stacks run from inside a manager's container: their labels carry that container's paths)
            self._infos = (self.eng.inspect(*[c["name"] for c in cs]) if cs else []) or []
            self.app.call_from_thread(self._render, cs, self.images if ims is None else ims, self.volumes if vols is None else vols)
        finally:
            self._busy = False
            self._last = time.monotonic()

    def _show_problem(self) -> None:
        self.app.query_one(f"#{self.p}-status", bm.Label).update(
            f"❌ {bm.escape_markup(self.eng.problem)}" + (" What's listed below is from before." if self.containers or self.stacks else ""))

    def _render(self, cs, ims, vols) -> None:
        self.containers, self.images, self.volumes = cs, ims, vols
        live = stacks_from(cs)
        map_stack_dirs(live, getattr(self, "_infos", []) or [])
        self.stacks = self._with_known(live)
        D = bm.DataTable
        t = self.app.query_one(f"#{self.p}-ct", D)
        cur = t.cursor_row
        t.clear()
        for c in cs:
            up = " ⬆" if c["name"] in self.updates else ""
            t.add_row(health_flag(c), c["name"] + up, c["image"][:48], c["status"][:34], c["ports"][:40],
                      c.get("cpu", ""), c.get("mem", ""), c["labels"].get("com.docker.compose.project", ""))
        if cur is not None and t.row_count:
            t.move_cursor(row=min(cur, t.row_count - 1))
        st = self.app.query_one(f"#{self.p}-st", D)
        st.clear()
        out = {x["name"] for x in self.outside_root()}
        for s in self.stacks:
            n = len(s["containers"])
            folder = s["dir"] + ("  ⚠ more than one container could hold its folder — not guessed" if
                                 s.get("dir_ambiguous") else
                                 "  ⚠ its folder isn't on this computer" if s.get("dir_missing") else
                                 "  📦 outside the stacks folder" if s["name"] in out else "") + \
                (f"  (run by {s['managed_by']})" if s.get("managed_by") else "")
            if s.get("down"):
                st.add_row("⏹", s["name"], "down", folder)
                continue
            st.add_row("✅" if s["running"] == n else ("○" if not s["running"] else "⚠️"), s["name"],
                       f"{s['running']} / {n}", folder)
        root = self._saved_root()
        self.app.query_one(f"#{self.p}-st-label", bm.Label).update(
            "🧩 Compose stacks" + (f" — in {root}" if root else " — ☰ Actions › 🧩 › 📁 choose one folder for them all")
            + " — Enter on one to edit, back up, start or stop it")
        if not root and not (self.app.state.get("stacks_root_asked") or {}).get(self.eng.name) and \
                self.eng.compose and self.app.current_view == self.view and len(self.app.screen_stack) == 1 and \
                not bm.DEMO:
            self.app.state.setdefault("stacks_root_asked", {})[self.eng.name] = True   # (asked once; 📁 any time)
            bm.save_state(self.app.state)
            self.choose_root(first=True)
        used = {}
        for c in cs:
            used.setdefault(c["image"], []).append(c["name"])
        im = self.app.query_one(f"#{self.p}-im", D)
        im.clear()
        for i in ims:
            users = used.get(i["ref"], []) + used.get(i["ref"].split(":")[0] if i["ref"].endswith(":latest") else "", [])
            im.add_row(i["ref"][:60], i["id"], str(i["size"]), str(i["created"])[:24], ", ".join(users)[:50] or "—")
        vo = self.app.query_one(f"#{self.p}-vo", D)
        vo.clear()
        for v in vols:
            vo.add_row(v["name"][:64], v["driver"], "no" if v["unused"] else "yes")
        nw = self.app.query_one(f"#{self.p}-nw", D)
        nw.clear()
        for n in self.networks:
            users = [c["name"] for c in cs if n["name"] in c.get("networks", [])]
            nw.add_row(n["name"] + (" 🔒" if n.get("internal") else ""), n["driver"], n.get("subnet", ""),
                       ", ".join(users)[:60] or "—")
        bad = sum(health_flag(c) in ("❌", "⚠️") for c in cs)
        running = sum(c["state"] == "running" for c in cs)
        via = " (via sudo)" if self.eng.base[0] == "sudo" else ""
        self.app.query_one(f"#{self.p}-status", bm.Label).update(
            f"{self.eng.name}{via}: {running} running of {len(cs)} containers, {len(self.stacks)} compose stack(s), "
            f"{len(ims)} images, {len(vols)} volumes" + (f" — [bold]{bad} need attention[/bold]" if bad else "")
            + (f" — ⚠️ the {' and '.join(self._unread)} couldn't be read now" if self._unread else "")
            + ("" if self.eng.compose else (" — compose isn't installed (Debian / Ubuntu: sudo apt install "
                                            "docker-compose-v2, or docker-compose)" if self.eng.name == "docker"
                                            else " — compose isn't installed (podman-compose)")))
        self.app.query_one(f"#{self.p}-ct-label", bm.Label).update(
            f"📦 Containers ({len(cs)}) — Enter on one for its actions" + (f" — ⬆ {len(self.updates)} with a newer "
                                                                           "image pulled" if self.updates else ""))

    def _sel(self, key: str, rows: list) -> dict | None:
        try:
            r = self.app.query_one(f"#{self.p}-{key}", bm.DataTable).cursor_row
        except Exception:
            return None
        return rows[r] if r is not None and 0 <= r < len(rows) else None

    # -- running things
    def _run(self, title: str, args: list[str], refresh: bool = True, ok_msg: str = "") -> None:
        def work() -> None:
            rc, out = self.eng.run(*args, timeout=600)
            self.app.call_from_thread(self.app._result, title, rc == 0,
                                      (ok_msg or "Done.") if rc == 0 else out.strip()[-1500:] or f"exit {rc}")
            if refresh:
                self.app.call_from_thread(self.refresh, True)
        self.app.set_status(f"⏳ {title}…")
        self.app.run_worker(work, thread=True, group=f"{self.p}-op")

    def _progress(self, title: str, cmd: list[str]) -> None:
        self.app._engine_restore_run(title, cmd, dict(os.environ))
        self.app.set_timer(3.0, lambda: self.refresh(True))

    def _terminal(self, cmd: list[str], banner: str) -> None:
        with self.app.suspend():
            print("\033[2J\033[H" + banner, flush=True)
            try:
                subprocess.run(cmd)
            except KeyboardInterrupt:
                pass
            try:
                input("\nPress Enter to return to backupmanager… ")
            except (EOFError, KeyboardInterrupt):
                pass
        self.refresh(True)

    def _text(self, title: str, args: list[str], timeout: int = 60) -> None:
        def work() -> None:
            rc, out = self.eng.run(*args, timeout=timeout)
            self.app.call_from_thread(self.app._show_text, title, out.strip() or "(nothing)")
        self.app.run_worker(work, thread=True, group=f"{self.p}-text")

    def _compose(self, s: dict, *args: str, lost_ok: bool = False) -> list[str] | None:
        if not self.eng.compose:
            self.app._result("Compose", False, f"Neither '{self.eng.name} compose' nor '{self.eng.name}-compose' is "
                                               "installed, so stacks can't be managed from here.")
            return None
        if s["dir"] and any(os.path.basename(c) == "podman-compose" for c in self.eng.compose):
            # (podman-compose has no --project-directory: run from the stack's folder — the move's own way)
            return self._podman_up_cmd(s, list(self.eng.compose), *args)
        gone = [x for x in s["files"].split(",") if x and not os.path.exists(x)]
        if gone and not lost_ok and os.path.isdir(s["dir"] or "/nonexistent"):      # (a restore brings the lost file back)
            self.app._result("🧩 " + s["name"], False, f"This stack is made of several compose files, and not all are there: "
                             f"{', '.join(gone)}. Without them it would start again with parts missing (volumes, ports, whole "
                             "services), so nothing was done. Put them back, or start it by hand.")
            return None
        cmd = list(self.eng.compose) + ["-p", s["name"]]
        if s["dir"]:
            cmd += ["--project-directory", s["dir"]]
        for f in [x for x in s["files"].split(",") if x]:
            cmd += ["-f", f]
        return cmd + list(args)

    # ================================================================ ☰ Actions
    def _menu(self, title: str, items: list, back: bool = True) -> None:
        if back:
            items = items + [("‹ Back", self.actions_menu)]
        fns = [f for _l, f in items]
        anchor = None   # ☰ Actions and its sub-menus drop down under the button (only row menus are centred)
        try:
            r = self.app.screen_stack[0].query_one(f"#{self.p}-actions").region
            if r.width:
                anchor = (max(0, r.x), r.y + r.height)
        except Exception:  # noqa: BLE001
            pass
        self.app.push_screen(bm.ActionMenuModal([(l, str(i)) for i, (l, _f) in enumerate(items)], anchor, title),
                             lambda v: fns[int(v)]() if v is not None else None)

    def actions_menu(self) -> None:
        if not self.ready:
            self.refresh(True)
            self.app.notify(f"Still connecting to {self.eng.name}…", timeout=4)
            return
        e = self.eng.name.capitalize()
        addons = []      # 🧩 what add-ons add to this page's menu (app 2026.12.10.183 and later)
        if hasattr(self.app, "_addon_entries"):
            addons = self.app._addon_entries(self.app._addon_where(self.view, False))
        self._menu(f"☰ {e} actions", [
            ("📦 Containers ›", self._m_containers), ("🧩 Compose stacks ›", self._m_stacks),
            ("🖼 Images ›", self._m_images), ("🌐 Networks ›", self._m_networks),
            ("💾 Volumes ›", self._m_volumes), ("🖥 System ›", self._m_system)] + addons, back=False)

    def _m_containers(self) -> None:
        unhealthy = [c for c in self.containers if "unhealthy" in c["status"].lower()]
        self._menu("📦 Containers", [
            ("➕ Run a new container…", self.run_new),
            ("🧩 Turn a container into a compose stack…", lambda: self._pick_container("🧩 Which container?",
                                                                                    self.to_compose, standalone=True)),
            ("💾 Back up a container's data…", lambda: self._pick_container("💾 Whose data?", self.backup_container)),
            ("▶ Start several…", lambda: self._multi("start", "▶ Start", lambda c: c["state"] != "running")),
            ("⏹ Stop several…", lambda: self._multi("stop", "⏹ Stop", lambda c: c["state"] == "running")),
            ("🔁 Restart several…", lambda: self._multi("restart", "🔁 Restart", lambda c: c["state"] == "running")),
            (f"🩺 Restart the unhealthy ones ({len(unhealthy)})", lambda: self._run(
                "🩺 Restarting unhealthy containers", ["restart"] + [c["name"] for c in unhealthy])
             if unhealthy else self.app._result("🩺 Unhealthy", True, "No container reports itself unhealthy.")),
            ("📋 Copy files into / out of a container…", lambda: self._pick_container("📋 Which container?",
                                                                                   self.copy_files)),
            ("🧑 Make the files a container writes yours…", lambda: self._pick_container("🧑 Which container?",
                                                                                      self.run_as_guide)),
            ("🔌 Port map — which container uses which host port", self.port_map)])

    def _m_stacks(self) -> None:
        running = [s for s in self.stacks if not s.get("down") and s["running"]]
        root = self._saved_root()
        out = self.outside_root()
        self._menu("🧩 Compose stacks", [
            (f"📁 Stacks folder: {root} — change…" if root else "📁 Choose the folder for all your stacks…",
             self.choose_root)] + ([(f"📦 {len(out)} stack(s) live outside it — move one in…",
                                    lambda: self._pick("📦 Move which stack into the stacks folder?",
                                                       [(x["name"], x["name"]) for x in out],
                                                       lambda n: self.move_stack(next(x for x in out
                                                                                      if x["name"] == n))))]
                                  if out else []) + [
            ("➕ New stack…", self.new_stack), ("📂 Open a compose folder…", self.open_folder),
            ("💾 Back up compose files…", self.backup_all),
            ("🗑 Delete a stack…", lambda: self._pick("🗑 Delete which stack?", [(x["name"], x["name"])
                                                                              for x in self.stacks],
                                                     lambda n: (lambda x: self._managed(x, "Delete", lambda: self.delete_stack(x)))(
                                                         next(x for x in self.stacks if x["name"] == n)))),
            ("♻ Restore a deleted stack…", lambda: self.app._trash_open({"stack"})),
            (f"⬆ Update every running stack ({len(running)}): pull & recreate", lambda: self.update_all(running)),
            ("✔ Check every compose file", self.check_all)])

    def _m_images(self) -> None:
        self._menu("🖼 Images", [
            ("⬇ Pull an image…", self.pull_image), ("🔨 Build an image from a folder (Dockerfile)…", self.build_image),
            ("🏷 Tag an image…", self.tag_image), ("💾 Save images to a file (for backup / another computer)…",
                                                  self.save_images),
            ("📥 Load images from a file…", self.load_images),
            ("🧹 Remove images no container uses…", self.prune_images)])

    def _m_networks(self) -> None:
        self._menu("🌐 Networks", [
            ("➕ Create a network…", self.create_network),
            ("🔌 Connect / disconnect a container…", lambda: self._pick_container("🔌 Which container?",
                                                                               self.net_connect)),
            ("🔍 Inspect a network…", lambda: self._pick_network("🔍 Which network?", lambda n: self._text(
                f"🌐 {n}", ["network", "inspect", n]))),
            ("🗑 Remove a network…", lambda: self._pick_network("🗑 Remove which network?", self.remove_network,
                                                               removable=True))])

    def _m_volumes(self) -> None:
        self._menu("💾 Volumes", [
            ("➕ Create a volume…", self.create_volume),
            ("💾 Back up a volume…", lambda: self._pick_volume("💾 Back up which volume?", self.backup_volume)),
            ("📥 Restore a volume from a tarball…", lambda: self._pick_volume("📥 Restore which volume?",
                                                                            self.restore_volume))])

    def _m_system(self) -> None:
        self._menu("🖥 System", [
            ("📊 Disk use (images, containers, volumes, build cache)", lambda: self._text(
                f"📊 {self.eng.name} disk use", ["system", "df", "-v"], 120)),
            ("ℹ Engine information", lambda: self._text(f"ℹ {self.eng.name} info", ["info"])),
            ("📈 Live resource use", self.live_stats),
            ("📡 Watch events live (Ctrl+C to stop)", lambda: self._terminal(
                self.eng.base + ["events"], f">>> {self.eng.name} events — Ctrl+C to stop.\n")),
            ("🔐 Log in to a registry (Docker Hub, ghcr.io…)", self.registry_login),
            ("🧹 Clean up…", self.cleanup)])

    # -- pickers
    def _pick(self, title: str, opts: list, then, note: str = "") -> None:
        if not opts:
            self.app._result(title, True, "Nothing to choose from.")
            return
        fields = ([{"kind": "note", "value": note}] if note else []) + \
            [{"kind": "select", "id": "x", "label": "Choose:", "options": opts, "value": opts[0][1]}]
        self.app.push_screen(bm.FormModal(title, fields, "Next ›", "primary"), lambda v: v and then(v["x"]))

    def _pick_container(self, title: str, then, standalone: bool = False) -> None:
        cs = [c for c in self.containers if not standalone or not c["labels"].get("com.docker.compose.project")]
        self._pick(title, [(f"{c['name']} ({c['state']}, {c['image'][:40]})", c["name"]) for c in cs],
                   lambda n: then(next(c for c in self.containers if c["name"] == n)),
                   "Only containers that aren't already part of a compose stack." if standalone else "")

    def _pick_network(self, title: str, then, removable: bool = False) -> None:
        nets = [n for n in self.networks if not removable or n["name"] not in ("bridge", "host", "none", "podman")]
        self._pick(title, [(f"{n['name']} ({n['driver']}{', ' + n['subnet'] if n.get('subnet') else ''})", n["name"])
                           for n in nets], then)

    def _pick_volume(self, title: str, then) -> None:
        self._pick(title, [(f"{v['name']}{'' if not v['unused'] else '  (not in use)'}", v["name"])
                           for v in self.volumes], then)

    # -- containers
    def _multi(self, verb: str, title: str, which) -> None:
        cs = [c for c in self.containers if which(c)]
        if not cs:
            self.app._result(title, True, "No containers in a state where that makes sense.")
            return
        self.app.push_screen(bm.JobChecklistModal(f"{title} which containers?", [(c["name"], c["name"]) for c in cs],
                                                  set(), "Tick the containers.", f"{title} Selected", None),
                             lambda ch: ch and self._run(f"{title}: {', '.join(ch)}", [verb] + list(ch)))

    def port_map(self) -> None:
        rows = []
        for c in self.containers:
            for part in [x.strip() for x in c["ports"].split(",") if "->" in x]:
                host, cont = part.split("->", 1)
                rows.append((host.rsplit(":", 1)[-1], host, cont, c["name"], c["state"]))
        rows.sort(key=lambda r: (int(re.sub(r"\D.*", "", r[0]) or 0), r[3]))
        txt = "\n".join(f"{r[1]:>22}  →  {r[2]:<14} {r[3]}" + ("" if r[4] == "running" else f"  ({r[4]})")
                        for r in rows)
        self.app._show_text(f"🔌 {self.eng.name} port map", txt or "No container publishes a port on the host.")

    def run_new(self) -> None:
        root = self._stacks_root() or str(bm.HOME / "docker")
        nets = [n["name"] for n in self.networks if n["name"] not in ("host", "none")]
        fields = [
            {"kind": "input", "id": "name", "label": "Name:", "placeholder": "e.g. uptime-kuma"},
            {"kind": "input", "id": "image", "label": "Image:", "placeholder": "e.g. louislam/uptime-kuma:1"},
            {"kind": "select", "id": "as", "label": "Create it as:", "value": "stack", "options": [
                ("🧩 A compose stack — recommended: you can edit it and back it up from here", "stack"),
                (f"📦 A plain container ({self.eng.name} run)", "run")]},
            {"kind": "textarea", "id": "ports", "label": "Ports, one per line (host:container, e.g. 3001:3001):"},
            {"kind": "textarea", "id": "vols", "label": "Folders / volumes, one per line (./data:/app/data, "
                                                       "/srv/media:/media:ro, or volume-name:/data):"},
            {"kind": "textarea", "id": "env", "label": "Environment, one NAME=value per line (a stack keeps "
                                                      "them in its .env file):"},
            {"kind": "select", "id": "restart", "label": "Restart:", "value": "unless-stopped", "options": [
                ("unless-stopped — come back after reboots unless you stopped it", "unless-stopped"),
                ("always", "always"), ("on-failure — only after a crash", "on-failure"), ("no", "no")]},
            {"kind": "select", "id": "net", "label": "Network:", "value": "",
             "options": [("Default", "")] + [(n, n) for n in nets] + [("host — share this computer's network", "host")]},
            {"kind": "input", "id": "parent", "label": "Stack folder goes in (stacks only):", "value": root},
            {"kind": "select", "id": "owner", "label": "Files it writes belong to:", "value": "you", "options": [
                ("You, where the image is made for it (PUID/PGID images, Podman) — recommended: your backups can "
                 "read them", "you"),
                ("You, for any image (user: — some images then won't start, e.g. the official nginx)", "you-all"),
                ("Whoever the image decides (often root)", "image")]},
            {"kind": "checkbox", "id": "start", "value": True, "label": "Start it now"},
        ]

        def lines(t: str) -> list[str]:
            return [x.strip() for x in (t or "").splitlines() if x.strip() and not x.strip().startswith("#")]

        def validate(v) -> str | None:
            if not re.match(r"^[a-zA-Z0-9][a-zA-Z0-9_.-]*$", v["name"]):
                return "Name: letters, digits, '.', '-' and '_' (starting with a letter or digit)."
            if not v["image"]:
                return "Which image should it run?"
            for pl in lines(v["ports"]):
                if not re.match(r"^(\[?[0-9a-fA-F.:]+\]?:)?\d+(-\d+)?(:\d+(-\d+)?)?(/(tcp|udp|sctp))?$", pl):
                    return f"Port '{pl}' should look like 8080:80 (or 53:53/udp)."
            for vl in lines(v["vols"]):
                if ":" not in vl:
                    return f"'{vl}' should be source:/path/in/container."
                if v["as"] == "run" and vl.startswith("."):
                    return f"'{vl}': a plain container needs a full path (/…) — ./ paths only work in a stack."
            for el in lines(v["env"]):
                if "=" not in el:
                    return f"'{el}' should be NAME=value."
            if v["as"] == "stack" and (v["name"].lower() in self._known()
                                       or any(s["name"] == v["name"].lower() for s in self.stacks)):
                return f"A stack called {v['name']} already exists."
            if any(c["name"] == v["name"] for c in self.containers):
                return f"A container called {v['name']} already exists."
            return None

        def go(v) -> None:
            if not v:
                return
            if v.get("owner", "you") == "image":
                finish(v, {"how": "", "keys": {}, "env": {}, "args": []})
            else:
                self._with_plan(v["image"], lambda plan: finish(v, plan))

        def finish(v, plan) -> None:
            name, ports, vols, env = v["name"], lines(v["ports"]), lines(v["vols"]), lines(v["env"])
            if plan["how"] == "user" and v.get("owner", "you") != "you-all":   # (an image not made for it may break)
                plan = {**plan, "keys": {}, "args": []}
            have = {e.split("=", 1)[0] for e in env}
            env += [f"{k}={x}" for k, x in plan["env"].items() if k not in have]
            folder = os.path.join(os.path.expanduser(v["parent"]), name)   # folder named after the container
            self._make_bind_dirs(vols, folder if v["as"] == "stack" else "")
            if v["as"] == "run":
                args = ["run", "-d", "--name", name, "--restart", v["restart"]] + plan["args"]
                for pl in ports:
                    args += ["-p", pl]
                for vl in vols:
                    src, rest = vl.split(":", 1)
                    args += ["-v", f"{os.path.expanduser(src)}:{rest}"]
                if env:
                    # (values like POSTGRES_PASSWORD never on the command line — `ps` shows it to everyone, and with
                    # sudo it lands in sudo's log: a file only you can read, which docker reads as it starts; removed
                    # a few minutes later — the container keeps its copy)
                    edir = os.path.join(str(bm.CONFIG_DIR), "container-env")
                    os.makedirs(edir, mode=0o700, exist_ok=True)
                    os.chmod(edir, 0o700)
                    for old in os.listdir(edir):        # (one left behind by an app closed within 5 minutes)
                        op = os.path.join(edir, old)
                        if time.time() - os.path.getmtime(op) > 300:
                            os.unlink(op)
                    efile = os.path.join(edir, f"{name}.env")
                    fd = os.open(efile, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
                    with os.fdopen(fd, "w") as fh:
                        fh.write("\n".join(env) + "\n")
                    args += ["--env-file", efile]
                    self.app.set_timer(300.0, lambda f=efile: os.path.exists(f) and os.unlink(f))
                if v["net"]:
                    args += ["--network", v["net"]]
                args.append(v["image"])
                if not v["start"]:
                    args[0:2] = ["create"]
                self._progress(f"📦 {name}", self.eng.base + args)
                return
            q = json.dumps
            y = [f"services:\n  {name.lower()}:\n    image: {q(v['image'])}\n    container_name: {q(name)}\n"
                 f"    restart: {v['restart']}"] + run_as_compose_lines(plan)
            if env:
                y.append("    env_file: .env")
            if v["net"] == "host":
                y.append("    network_mode: host")
            if ports and v["net"] != "host":
                y.append("    ports:\n" + "\n".join(f"      - {q(pl)}" for pl in ports))
            named = sorted({vl.split(":", 1)[0] for vl in vols if not vl.startswith(("/", ".", "~", "$"))})
            if vols:
                y.append("    volumes:\n" + "\n".join(f"      - {q(vl)}" for vl in vols))
            if v["net"] and v["net"] != "host":
                y.append(f"    networks:\n      - {q(v['net'])}\nnetworks:\n  {q(v['net'])}:\n    external: true")
            if named:
                y.append("volumes:\n" + "\n".join(f"  {q(n)}: {{}}" for n in named))
            # (quoted the way compose reads them as typed: a password with $ in it was changed by compose's
            # ${VAR} substitution — the container got a different password than the one you typed)
            self._create_stack(name.lower(), folder, "\n".join(y) + "\n", "".join(_env_line(e) + "\n" for e in env),
                               v["start"])
        self.app.push_screen(bm.FormModal("➕ Run a new container", fields, "Create", "success", validate), go)

    def _create_stack(self, name: str, folder: str, compose: str, env: str, start: bool) -> str:
        """The stack's (project) name once written, "" if not. (Callers that remove a container afterwards must
        check: its settings live only in it — and use the name returned: it's what the stack was saved under.)"""
        # (the container and its service keep their own names; two names that come out the same here — my.app next
        # to an existing my-app — would be one project: the second would take the first over)
        name = stack_project_name(name)
        if name in self._known() or any(x.get("name") == name for x in self.stacks):
            self.app._result("➕ New", False, f"A stack called {name} exists already — choose another name.")
            return ""
        if find_compose_file(folder):
            self.app._result("➕ New", False, f"{folder} already has a compose file — use 📂 Open instead.")
            return ""
        if env and os.path.lexists(os.path.join(folder, ".env")):   # (someone's settings and passwords: never replaced)
            self.app._result("➕ New", False, f"{folder} already has a .env file — move it away first, or pick another "
                             "folder.")
            return ""
        try:
            os.makedirs(folder, exist_ok=True)
            cf = os.path.join(folder, self._compose_name())
            with open(cf, "w", encoding="utf-8") as fh:
                fh.write(compose)
            if env:
                fd = os.open(os.path.join(folder, ".env"), os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
                with os.fdopen(fd, "w") as fh:
                    fh.write(env)
        except OSError as e:
            self.app._result("➕ New", False, f"Couldn't write {folder}: {e.strerror}")
            return ""
        self._remember(name, folder, cf)
        s = {"name": name, "dir": folder, "files": cf, "containers": [], "running": 0, "down": True}
        if start:
            self._up(s, f"▶ {name} up", "up", "-d")
        else:
            self.refresh(True)
            self.edit_stack(s)
        return name

    # -- files a container writes: yours
    def _run_as_plan(self, image: str, container_user: str = "", pull: bool = False) -> dict:
        """(in a worker thread: it may inspect and pull the image) container_user: what a container already runs
        as (its user: setting) — it decides, not the image's own USER."""
        iu = container_user
        if not iu and (self.eng.name == "podman" or self.eng.rootless):   # (only there does the image's USER count)
            rc, out = self.eng.run("image", "inspect", "--format", "{{.Config.User}}", image, timeout=20)
            if rc != 0 and pull:   # (a new container's image usually isn't here yet: its own user decides keep-id)
                self.app.call_from_thread(self.app.set_status, f"⬇ Pulling {image} to see which user it runs as…")
                self.eng.run("pull", image, timeout=1800)
                rc, out = self.eng.run("image", "inspect", "--format", "{{.Config.User}}", image, timeout=20)
            iu = out.strip() if rc == 0 else ""
        return run_as_you(image, self.eng.name, self.eng.rootless, os.getuid(), os.getgid(), iu)

    def _with_plan(self, image: str, then) -> None:
        def work() -> None:
            plan = self._run_as_plan(image, pull=True)
            self.app.call_from_thread(then, plan)
        self.app.run_worker(work, thread=True, group=f"{self.p}-op")

    @staticmethod
    def _make_bind_dirs(vols: list[str], stack_dir: str) -> None:
        """Make a container's folders yourself before it starts: one that doesn't exist, Docker makes as root."""
        for vl in vols:
            src = vl.split(":", 1)[0]
            if src.startswith(("./", "../")) and stack_dir:
                src = os.path.normpath(os.path.join(stack_dir, src))
            elif src.startswith("~"):
                src = os.path.expanduser(src)
            if not src.startswith("/") or os.path.exists(src) or "$" in src or os.path.splitext(src)[1]:
                continue         # (a named volume, a variable, or most likely a file: never made as a folder)
            try:
                os.makedirs(src, exist_ok=True)
            except OSError:
                pass             # (a place you can't write: Docker makes it, as before)

    def run_as_guide(self, c: dict) -> None:
        """Explains who the files this container writes belong to, and the steps to make them yours. Changes
        nothing: the compose edit is yours to make (📝 Edit), the one-time chown is shown, not run."""
        n = c["name"]

        def work() -> None:
            info = self.eng.inspect_one(n)
            if info is None:
                self._cant_ask(f"🧑 {n}: whose files", n)
                return
            cu = str((info.get("Config") or {}).get("User") or "")
            self.app.call_from_thread(self._run_as_show, c, info, self._run_as_plan(c.get("image", ""), cu))
        self.app.run_worker(work, thread=True, group=f"{self.p}-op")

    def _cant_ask(self, title: str, name: str) -> None:
        """(from a worker thread) No answer about a container: said as that, never "it has nothing"."""
        self.app.call_from_thread(self.app._result, title, False, f"Couldn't ask {self.eng.name} about {name}, so nothing was done. "
                                  f"Try again in a moment.\n\n{self.eng.failed}")

    def _run_as_show(self, c: dict, info: dict, plan: dict) -> None:
        n, uid, gid = c["name"], os.getuid(), os.getgid()
        cfg = info.get("Config") or {}
        user = str(cfg.get("User") or "")
        env = dict(e.partition("=")[::2] for e in cfg.get("Env") or [])
        puid = env.get("PUID", env.get("PLEX_UID", ""))
        userns = str((info.get("HostConfig") or {}).get("UsernsMode") or "")
        if "keep-id" in " ".join(map(str, cfg.get("CreateCommand") or [])):   # (podman says "private" for keep-id)
            userns = "keep-id"
        binds = [m for m in info.get("Mounts") or [] if m.get("Type") == "bind" and m.get("RW") is not False
                 and not NOT_DATA_MOUNT.search(str(m.get("Source", "")))]
        vols = [m for m in info.get("Mounts") or [] if m.get("Type") == "volume"]
        labels = c.get("labels") or {}
        proj = labels.get("com.docker.compose.project")
        svc = labels.get("com.docker.compose.service", n)
        L = [f"🧑 Who owns the files {n} writes", "",
             "A backup runs as you, so it can only read files you can read. A container that writes as root (or as a",
             "user of its own) makes files your backup skips. Running it as you fixes that for good.", "",
             f"Now: user: {user or '(not set — the image decides)'}" + (f"   PUID={puid}" if puid else "")
             + (f"   userns: {userns}" if userns else "")
             + f"   ({self.eng.name}{', rootless' if self.eng.rootless else ''})"]
        done = (plan["how"] == "fine" or (plan["how"] == "user" and user.split(":")[0] == str(uid))
                or (plan["how"] == "puid" and puid == str(uid))
                or (plan["how"] == "keepid" and "keep-id" in userns)
                or (plan["how"] == "keepid-puid" and "keep-id" in userns and puid == str(uid)))
        if plan["how"] == "db":
            L += ["", f"It's a database: {plan['why']}."]
        elif plan["how"] == "subid":
            L += ["", f"⚠️ {plan['why']}."]
        elif done:
            L += ["", f"✅ It already runs so its files are yours ({plan['why'] or 'it runs as you'})."]
        else:
            L += ["", f"Why this way: {plan['why']}.", "", "1. Change its settings"]
            add = run_as_compose_lines(plan, "     ") + [f"     environment: {k}={x}" for k, x in plan["env"].items()]
            if proj:
                L += [f"   In its stack ({proj}): ☰ Actions › 🧩 Compose stacks › that stack › 📝 Edit, and under",
                      f"   services › {svc}: add", *add,
                      "   then Save & Apply (it recreates the container; its data stays in its folders)."]
            else:
                L += ["   It's a plain container: its settings can't be changed in place. Easiest: ☰ Actions ›",
                      "   📦 Containers › 🧩 Turn a container into a compose stack, then edit that stack and add", *add]
        if binds and plan["how"] not in ("db", "subid") and not done:
            sdir = labels.get("com.docker.compose.project.working_dir", "")
            L += ["", "2. Once, give the files it already made back to you (stop the container first)"]
            for m in binds[:8]:
                src = str(m.get("Source") or "")
                if not chown_safe(src, str(bm.HOME), sdir):
                    L.append(f"   ⚠️ {src}: not a folder of yours alone (a system or shared folder, or a file) — no "
                             "command for it: check who else uses it first")
                elif self.eng.name == "podman":
                    L.append(f"   podman unshare chown -R 0:0 {shlex.quote(src)}")
                else:
                    L.append(f"   sudo chown -R {uid}:{gid} {shlex.quote(src)}")
            if self.eng.name == "podman":
                L.append("   (podman unshare: inside your containers' user space 0 is you — so this makes them yours)")
        if vols:
            L += ["", f"💾 It also keeps data in named volume(s): {', '.join(str(m.get('Name') or '?') for m in vols)} —",
                  "   in a folder only root may open. Back them up with 💾 Volumes › Back up, or mount a folder of",
                  "   yours instead."]
        if not binds and not vols:
            L += ["", "It writes into no folder of this computer, so there's nothing a backup would miss."]
        L += ["", "Then check it: the backup's menu › 🔍 What can it read? (permissions check)."]
        self.app._show_text(f"🧑 {n}: whose files", "\n".join(L))

    def to_compose(self, c: dict) -> None:
        def work() -> None:
            info = self.eng.inspect_one(c["name"])
            img = self.eng.inspect_one(info.get("Image") or c["image"]) if info else None
            if info and img is None and "no such" in self.eng.failed.lower():
                img = {}                # (it answered: the image was removed since. Asking again would never help)
            if info is None or img is None:
                # (without the image, its own settings would all be written down as if you had chosen them)
                self._cant_ask("🧩 To compose", c["name"] if info is None else f"the image of {c['name']}")
                return
            self.app.call_from_thread(self._to_compose_form, c, info, img)
        self.app.run_worker(work, thread=True, group=f"{self.p}-op")

    def _to_compose_form(self, c: dict, info: dict, img: dict) -> None:
        if not info:
            self.app._result("🧩 To compose", False, f"Couldn't inspect {c['name']}.")
            return
        compose, env = compose_from_inspect(info, img)
        name = stack_project_name(c["name"])
        root = self._stacks_root() or str(bm.HOME / "docker")
        fields = [
            {"kind": "note", "value": f"Built from {c['name']}'s current settings (its environment goes into .env). "
                                      "Check it — anything unusual (devices, special options) may need a touch-up."},
            {"kind": "text", "value": compose + ("\n# .env\n" + "\n".join(
                re.sub(r"=.*", "=…", l) for l in env.splitlines()) if env else "")},
            {"kind": "input", "id": "folder", "label": "Save it in:", "value": os.path.join(root, c["name"])},
            {"kind": "checkbox", "id": "switch", "value": False,
             "label": f"Switch over now — remove the old {c['name']} container and start it from the stack "
                      "(volumes and folders are kept; the container is recreated)"},
        ]

        def go(v) -> None:
            if not v:
                return
            folder = os.path.expanduser(v["folder"])
            if v["switch"]:
                rc_i, how = self.eng.run("inspect", "-f", "{{.HostConfig.AutoRemove}}", c["name"])
                if rc_i != 0 or how.strip() == "true":
                    self.app._result("🧩 To compose", False, f"{c['name']} removes itself — and its unnamed volumes — the moment "
                                     "it stops (--rm), or couldn't be asked. Make the stack without switching over, copy its "
                                     "data, then change over by hand." if rc_i == 0 else f"Couldn't ask about {c['name']}.")
                    return
                # (stopped first, so it can finish writing; rm -f is a kill)
                rm = ["sh", "-c", shlex.join(self.eng.base + ["stop", c["name"]]) + " && " +
                      shlex.join(self.eng.base + ["rm", c["name"]])]
                if find_compose_file(folder):
                    self.app._result("🧩 To compose", False, f"{folder} already has a compose file.")
                    return
                # (the container is removed next: only once its stack was really written — its settings, passwords
                # included, live only in it)
                made = self._create_stack(name, folder, compose, env, False)
                if not made:
                    return
                s = {"name": made, "dir": folder, "files": os.path.join(folder, self._compose_name())}
                up = self._compose(s, "up", "-d")
                if up:
                    self._progress(f"🧩 Switching {c['name']} to the {made} stack",
                                   ["bash", "-c", f"{shlex.join(rm)} && {shlex.join(up)}"])
            else:
                self._create_stack(name, folder, compose, env, False)
        self.app.push_screen(bm.FormModal(f"🧩 {c['name']} as a compose stack", fields, "Create Stack", "success"), go)

    def backup_container(self, c: dict) -> None:
        def work() -> None:
            info = self.eng.inspect_one(c["name"])
            if info is None:
                self._cant_ask("💾 " + c["name"], c["name"])
                return
            paths = container_data_paths(info)
            self.app.call_from_thread(lambda: self._backup_scan(c["name"], [(
                f"Its folders & volumes ({len(paths)}): " + ", ".join(paths)[:150], "data", paths)])
                if paths else self.app._result("💾 " + c["name"], True,
                                               "It has no folders or volumes of its own — nothing to back up "
                                               "beyond its image (🖼 Images › Save images)."))
        self.app.run_worker(work, thread=True, group=f"{self.p}-op")

    def copy_files(self, c: dict) -> None:
        chosen = {"host": str(bm.HOME)}

        def browse(modal) -> None:
            def picked(path) -> None:
                if path:
                    chosen["host"] = path
                    modal.set_status("browse", f"→ {path}")
            self.app.push_screen(bm.FolderBrowserModal(bm.LOCAL_SOURCE, "Local disk", chosen["host"],
                                                       title="📂 The folder on this computer"), picked)
        fields = [
            {"kind": "select", "id": "dir", "label": "Direction:", "value": "out", "options": [
                (f"⬅ Out of {c['name']} → this computer", "out"), (f"➡ From this computer → into {c['name']}", "in")]},
            {"kind": "input", "id": "cpath", "label": "Path inside the container (file or folder):",
             "placeholder": "e.g. /app/config"},
            {"kind": "button", "id": "browse", "label": "📂 Folder on this computer…", "status": f"→ {chosen['host']}",
             "on_press": browse},
            {"kind": "input", "id": "hfile", "label": "…or a file / folder name inside it to copy in (optional):"},
        ]

        def go(v) -> None:
            if not v or not v["cpath"].startswith("/"):
                if v:
                    self.app.notify("The container path must start with /.", severity="error")
                return
            host = os.path.join(chosen["host"], v["hfile"]) if v["hfile"] else chosen["host"]
            if v["dir"] == "out":
                self._run(f"📋 {c['name']}:{v['cpath']} → {host}", ["cp", f"{c['name']}:{v['cpath']}", host],
                          refresh=False, ok_msg=f"Copied to {host}.")
            else:
                self._run(f"📋 {host} → {c['name']}:{v['cpath']}", ["cp", host, f"{c['name']}:{v['cpath']}"],
                          refresh=False, ok_msg="Copied.")
        self.app.push_screen(bm.FormModal(f"📋 Copy files — {c['name']}", fields, "Copy", "primary"), go)

    # -- stacks
    def update_all(self, stacks: list[dict]) -> None:
        skipped = [s["name"] for s in stacks if s.get("managed_by")]
        stacks = [s for s in stacks if not s.get("managed_by")]
        if skipped:
            self.app.notify(f"Left to their manager (update them there): {', '.join(skipped)}", timeout=12)
        if not stacks or not self.eng.compose:
            self.app._result("⬆ Update", True, "No running stacks." if self.eng.compose else "Compose isn't installed.")
            return
        cmds, going = ["bad="], []
        for s in stacks:
            pull, up = self._compose(s, "pull"), self._compose(s, "up", "-d")
            if not pull or not up:      # (its compose file is gone: said above; the others go on)
                continue
            going.append(s)
            # (the others go on when one fails — but the whole then ends as failed, with the names last)
            cmds.append(f"echo {shlex.quote('>>> ' + s['name'])} && {shlex.join(pull)} && {shlex.join(up)} || "
                        f"{{ echo {shlex.quote('❌ ' + s['name'] + ' failed')}; "
                        f"bad=\"${{bad:+$bad, }}\"{shlex.quote(s['name'])}; }}")
        if not going:
            return
        cmds.append('[ -z "$bad" ] || { echo "❌ Not updated: $bad"; exit 1; }')
        stacks = going
        self.app._confirm(f"⬆ Update {len(stacks)} stack(s)?", "Pulls newer images for every running stack and "
                          "recreates the containers whose image changed (a short restart each):\n\n"
                          + "\n".join(f"• {s['name']}" for s in stacks), "Update All",
                          lambda: self._progress("⬆ Updating every running stack", ["bash", "-c", "; ".join(cmds)]),
                          "primary")

    def check_all(self) -> None:
        out, bad = [], 0
        for s in self.stacks:
            for f in self._stack_files(s):
                c, _e = read_text(f)
                e, _e2 = read_text(os.path.join(s["dir"], ".env")) if s.get("dir") else ("", "")
                if c is None:
                    out.append(f"🔒 {s['name']}: {f} — only root can read it (open it with 📝 Edit)")
                    continue
                probs = lint_compose(c, e or "", s.get("dir", ""), self.eng.name, self.eng.rootless,
                                     len(self._stack_files(s)) > 1) + \
                    lint_env(e or "")
                errs = [p for p in probs if p["sev"] == "❌"]
                bad += bool(errs)
                out.append(f"{'❌' if errs else ('⚠️' if probs else '✅')} {s['name']} — {f}")
                out += [f"     {p['sev']} {'.env ' if p['target'] == 'env' else ''}line {p['line']}: {p['msg']}"
                        for p in probs[:8]]
        self.app._result("✔ Compose files", not bad, "\n".join(out) or "No compose stacks found."
                         + "\n\nOpen a stack with 📝 Edit to see suggestions and 🪄 fixes.")

    # -- images
    def pull_image(self) -> None:
        self.app.push_screen(bm.FormModal("⬇ Pull an image", [
            {"kind": "input", "id": "ref", "label": "Image:", "placeholder": "e.g. nginx:latest or ghcr.io/owner/app:1"}],
            "Pull", "primary"), lambda v: v and v["ref"] and self._progress(f"⬇ {v['ref']}",
                                                                           self.eng.base + ["pull", v["ref"]]))

    def build_image(self) -> None:
        def picked(folder) -> None:
            if not folder:
                return
            df = next((n for n in ("Dockerfile", "Containerfile") if os.path.isfile(os.path.join(folder, n))), "")
            if not df:
                self.app._result("🔨 Build", False, f"No Dockerfile or Containerfile in {folder}.")
                return
            self.app.push_screen(bm.FormModal("🔨 Build an image", [
                {"kind": "note", "value": f"Builds {os.path.join(folder, df)}."},
                {"kind": "input", "id": "tag", "label": "Name it (image:tag):",
                 "value": f"{os.path.basename(folder.rstrip('/')).lower()}:latest"},
                {"kind": "checkbox", "id": "pull", "value": True, "label": "Pull a newer base image first"}],
                "Build", "primary"),
                lambda v: v and self._progress(f"🔨 Building {v['tag']}", self.eng.base + [
                    "build"] + (["--pull"] if v["pull"] else []) + ["-t", v["tag"], "-f", os.path.join(folder, df),
                                                                     folder]))
        self.app.push_screen(bm.FolderBrowserModal(bm.LOCAL_SOURCE, "Local disk", str(bm.HOME),
                                                   title="📂 The folder with the Dockerfile"), picked)

    def tag_image(self) -> None:
        ims = [i for i in self.images if not i["dangling"]]

        def go(ref) -> None:
            self.app.push_screen(bm.FormModal(f"🏷 Tag {ref}", [
                {"kind": "input", "id": "new", "label": "New name (image:tag):", "placeholder": "e.g. myapp:backup"}],
                "Tag", "primary"), lambda v: v and v["new"] and self._run(f"🏷 {ref} → {v['new']}",
                                                                          ["tag", ref, v["new"]]))
        self._pick("🏷 Tag which image?", [(i["ref"], i["ref"]) for i in ims], go)

    def save_images(self) -> None:
        used = {c["image"] for c in self.containers}
        ims = [i for i in self.images if not i["dangling"]]
        if not ims:
            self.app._result("💾 Save images", True, "No tagged images.")
            return

        def chosen(refs) -> None:
            if not refs:
                return

            def picked(folder) -> None:
                if not folder:
                    return
                zst = bool(shutil.which("zstd"))
                out = os.path.join(folder, f"{self.eng.name}-images-{time.strftime('%Y-%m-%d_%H%M%S')}.tar"
                                           + (".zst" if zst else ".gz"))
                comp = "zstd -T0 -q" if zst else "gzip"
                self._progress(f"💾 Saving {len(refs)} image(s)", ["bash", "-c", (
                    f"set -o pipefail; umask 077; {shlex.join(self.eng.base + ['save'] + list(refs))} | {comp} > "
                    f"{shlex.quote(out)} && echo {shlex.quote('>>> ✅ Saved ' + out)} || {{ rm -f {shlex.quote(out)}; exit 1; }}")])
            self.app.push_screen(bm.FolderBrowserModal(bm.LOCAL_SOURCE, "Local disk", str(bm.HOME),
                                                       title="📂 Save the image file in…"), picked)
        self.app.push_screen(bm.JobChecklistModal("💾 Save which images?", [(i["ref"] + ("  (in use)" if i["ref"] in used
                                                                                     else ""), i["ref"]) for i in ims],
                                                  {i["ref"] for i in ims if i["ref"] in used},
                                                  "Saves them into one file — load it on another computer (or after a "
                                                  "reinstall) with 📥 Load. Handy for images you built yourself or "
                                                  "that may disappear from their registry.", "💾 Save Selected", None),
                             chosen)

    def load_images(self) -> None:
        def go(v) -> None:
            if not v:
                return
            f = os.path.expanduser(v["file"])
            if not os.path.isfile(f):
                self.app.notify(f"{f} doesn't exist.", severity="error")
                return
            dec = "zstd -dc" if f.endswith(".zst") else ("gzip -dc" if f.endswith(".gz") else "cat")
            self._progress("📥 Loading images", ["bash", "-c", f"set -o pipefail; {dec} {shlex.quote(f)} | "
                                                               f"{shlex.join(self.eng.base + ['load'])}"])
        self.app.push_screen(bm.FormModal("📥 Load images from a file", [
            {"kind": "input", "id": "file", "label": "The file (.tar, .tar.gz or .tar.zst):",
             "placeholder": str(bm.HOME / "docker-images-….tar.zst")}], "Load", "primary"), go)

    def prune_images(self) -> None:
        used_ids = {c.get("image_id", "").replace("sha256:", "")[:12] for c in self.containers}
        used_refs = {c["image"] for c in self.containers}
        unused = [i for i in self.images if i["id"] not in used_ids and i["ref"] not in used_refs]
        if not unused:
            self.app._result("🧹 Images", True, "Every image is used by a container.")
            return
        self.app._confirm(f"🧹 Remove {len(unused)} unused image(s)?", "No container (running or stopped) uses these; "
                          "they'd be downloaded again if you need them:\n\n" + "\n".join(
                              f"• {i['ref']} ({i['size']})" for i in unused[:30]) +
                          (f"\n… and {len(unused) - 30} more" if len(unused) > 30 else ""), "Remove",
                          lambda: self._run("🧹 Removing unused images", ["image", "prune", "-a", "-f"]))

    # -- networks
    def network_menu(self) -> list:
        n = self._sel("nw", self.networks)
        if not n:
            return []
        items = [("🔍 Inspect", lambda: self._text(f"🌐 {n['name']}", ["network", "inspect", n["name"]])),
                 ("🔌 Connect a container to it…", lambda: self._pick_container(
                     f"🔌 Connect which container to {n['name']}?", lambda c: self._net_do("connect", n["name"], c)))]
        users = [c for c in self.containers if n["name"] in c.get("networks", [])]
        if users:
            items.append(("✂ Disconnect a container from it…", lambda: self._pick(
                f"✂ Disconnect from {n['name']}", [(c["name"], c["name"]) for c in users],
                lambda name: self._run(f"✂ {name} ✕ {n['name']}", ["network", "disconnect", n["name"], name]))))
        if n["name"] not in ("bridge", "host", "none", "podman"):
            items.append(("🗑 Remove this network…", lambda: self.remove_network(n["name"])))
        return items

    def create_network(self) -> None:
        try:
            ifaces = sorted(x for x in os.listdir("/sys/class/net") if x != "lo" and not x.startswith(("veth", "br-",
                                                                                                       "docker")))
        except OSError:
            ifaces = []
        fields = [
            {"kind": "input", "id": "name", "label": "Name:", "placeholder": "e.g. proxy"},
            {"kind": "select", "id": "driver", "label": "Type:", "value": "bridge", "options": [
                ("bridge — a private network on this computer (the usual choice)", "bridge"),
                ("macvlan — containers get their own address on your LAN", "macvlan"),
                ("ipvlan — like macvlan, sharing this computer's MAC address", "ipvlan")]},
            {"kind": "input", "id": "subnet", "label": "Subnet (optional for bridge, needed for macvlan/ipvlan):",
             "placeholder": "e.g. 172.30.0.0/24 or 192.168.1.0/24"},
            {"kind": "input", "id": "gw", "label": "Gateway (optional; for macvlan your router, e.g. 192.168.1.1):"},
            {"kind": "input", "id": "range", "label": "Only hand out addresses from (optional, e.g. 192.168.1.192/27 "
                                                      "— keep it outside your router's DHCP range):"},
            {"kind": "select", "id": "parent", "label": "LAN interface (macvlan / ipvlan):",
             "options": [(i, i) for i in ifaces] or [("(none found)", "")], "value": ifaces[0] if ifaces else ""},
            {"kind": "checkbox", "id": "internal", "value": False,
             "label": "Internal — containers on it can't reach the internet"},
            {"kind": "note", "value": "[dim]💡 With macvlan this computer can't talk to those containers directly "
                                      "(a Linux limitation) — other devices on the LAN can.[/dim]"},
        ]

        def validate(v) -> str | None:
            if not re.match(r"^[a-zA-Z0-9][a-zA-Z0-9_.-]*$", v["name"]):
                return "Name: letters, digits, '.', '-' and '_'."
            if any(n["name"] == v["name"] for n in self.networks):
                return f"There's already a network called {v['name']}."
            if v["driver"] != "bridge" and not (v["subnet"] and v["parent"]):
                return f"{v['driver']} needs a subnet (your LAN's) and an interface."
            for k in ("subnet", "range"):
                if v[k] and not re.match(r"^[0-9a-fA-F:.]+/\d{1,3}$", v[k]):
                    return f"'{v[k]}' should look like 192.168.1.0/24."
            return None

        def go(v) -> None:
            if not v:
                return
            args = ["network", "create", "-d", v["driver"]]
            if v["subnet"]:
                args += ["--subnet", v["subnet"]]
            if v["gw"]:
                args += ["--gateway", v["gw"]]
            if v["range"]:
                args += ["--ip-range", v["range"]]
            if v["driver"] != "bridge":
                args += ["-o", f"parent={v['parent']}"]
            if v["internal"]:
                args.append("--internal")
            self._run(f"➕ Network {v['name']}", args + [v["name"]],
                      ok_msg=f"Created. Use it in a compose file with networks: [{v['name']}] plus a top-level "
                             f"networks: {{{v['name']}: {{external: true}}}}.")
        self.app.push_screen(bm.FormModal("➕ Create a network", fields, "Create", "success", validate), go)

    def net_connect(self, c: dict) -> None:
        mine = c.get("networks", [])
        opts = [(f"🔌 Connect to {n['name']} ({n['driver']})", f"connect|{n['name']}") for n in self.networks
                if n["name"] not in mine and n["name"] not in ("host", "none")] + \
               [(f"✂ Disconnect from {n}", f"disconnect|{n}") for n in mine]
        self._pick(f"🌐 {c['name']} — networks", opts, lambda x: self._net_do(x.split("|")[0], x.split("|")[1], c),
                   f"On now: {', '.join(mine) or 'none'}")

    def _net_do(self, verb: str, net: str, c: dict) -> None:
        if verb == "connect":
            self.app.push_screen(bm.FormModal(f"🔌 {c['name']} → {net}", [
                {"kind": "input", "id": "ip", "label": "Fixed address (optional, must be inside the network's subnet):"},
                {"kind": "input", "id": "alias", "label": "Extra name other containers can use (optional):"}],
                "Connect", "primary"), lambda v: v is not None and self._run(
                    f"🔌 {c['name']} → {net}", ["network", "connect"] + (["--ip", v["ip"]] if v["ip"] else []) +
                    (["--alias", v["alias"]] if v["alias"] else []) + [net, c["name"]],
                    ok_msg="Connected (until the container is recreated — put it in the compose file to keep it)."))
        else:
            self._run(f"✂ {c['name']} ✕ {net}", ["network", "disconnect", net, c["name"]])

    def remove_network(self, name: str) -> None:
        users = [c["name"] for c in self.containers if name in c.get("networks", [])]
        if users:
            self.app._result("🗑 " + name, False, f"Still used by {', '.join(users)} — disconnect or remove them "
                             "first.")
            return
        self.app._confirm(f"Remove network {name}?", "No container uses it.", "Remove",
                          lambda: self._run(f"🗑 Network {name}", ["network", "rm", name]))

    # -- volumes
    def create_volume(self) -> None:
        self.app.push_screen(bm.FormModal("➕ Create a volume", [
            {"kind": "input", "id": "name", "label": "Name:", "placeholder": "e.g. app-data"}], "Create", "success"),
            lambda v: v and v["name"] and self._run(f"➕ Volume {v['name']}", ["volume", "create", v["name"]]))

    def _vol_mount(self, name: str) -> tuple[str, list[str]]:
        rc, out = self.eng.run("volume", "inspect", name)
        try:
            d = json.loads(out)[0] if rc == 0 else {}
        except (ValueError, IndexError):
            d = {}
        return d.get("Mountpoint") or d.get("mountpoint") or "", []

    def backup_volume(self, name: str) -> None:
        def work() -> None:
            mp, _u = self._vol_mount(name)
            rc, out = self.eng.run("ps", "-q", "--filter", f"volume={name}", "--filter", "status=running")
            running = len(out.split()) if rc == 0 else None
            if not mp:
                self.app.call_from_thread(self.app._result, "💾 " + name, False, "Couldn't find where its data lives.")
                return
            lbl = f"Volume {name}: {mp}" + (f" — ⚠️ {running} running container(s) use it" if running else
                                                 " — ⚠️ couldn't ask whether running containers use it" if running is None else "")
            self.app.call_from_thread(self._backup_scan, f"volume-{name}", [(lbl, "vol", [mp])])
        self.app.run_worker(work, thread=True, group=f"{self.p}-op")

    def restore_volume(self, name: str) -> None:
        def work() -> None:
            mp, _u = self._vol_mount(name)
            rc, out = self.eng.run("ps", "-a", "--filter", f"volume={name}", "--filter", "status=running", "--filter",
                                   "status=paused", "--filter", "status=restarting", "--format", "{{.Names}}")
            if rc != 0:      # (no answer isn't "nobody uses it")
                self.app.call_from_thread(self.app._result, "📥 " + name, False, "Couldn't ask which containers use it — "
                                          "nothing was changed.")
                return
            running = out.split()
            self.app.call_from_thread(self._restore_form, name, mp, running)
        self.app.run_worker(work, thread=True, group=f"{self.p}-op")

    def _restore_form(self, name: str, mp: str, running: list[str]) -> None:
        if not mp:
            self.app._result("📥 " + name, False, "Couldn't find where its data lives.")
            return
        if running:
            self.app._result("📥 " + name, False, f"Stop the containers using it first: {', '.join(running)} "
                             "(Actions › Containers › Stop several).")
            return
        last = self.app.state.get("compose_backup_dest") or {}
        # (only a folder of this computer: a cloud's was used as if it were here)
        default_dir = last.get("folder") if os.path.isabs(str(last.get("folder") or "")) and \
            (last.get("source") or last.get("src") or bm.LOCAL_SOURCE) == bm.LOCAL_SOURCE else str(bm.HOME / "backupmanager-compose-backups")
        fields = [
            {"kind": "note", "value": f"Puts a tarball made with 💾 Back up (to a tarball) back into {name} "
                                      f"({mp}). Needs sudo — the files keep their original owners."},
            {"kind": "input", "id": "file", "label": "Tarball (.tar.zst / .tar.gz, optionally .gpg):",
             "value": default_dir + "/"},
            {"kind": "input", "id": "pw", "label": "Passphrase (only for .gpg files):", "password": True},
            {"kind": "checkbox", "id": "wipe", "value": True,
             "label": "Empty the volume first — otherwise files not in the backup stay"},
            {"kind": "checkbox", "id": "keep", "value": True,
             "label": "Keep what's in it now, as a tarball next to your other ones"},
        ]

        def go(v) -> None:
            if not v:
                return
            f = os.path.expanduser(v["file"])
            if not os.path.isfile(f):
                self.app.notify(f"{f} isn't a file.", severity="error")
                return
            if f.endswith(".gpg") and not v["pw"]:
                self.app.notify("That file is encrypted — type its passphrase.", severity="error")
                return
            if not self.app._prime_sudo():
                return
            base = f[:-4] if f.endswith(".gpg") else f
            dec = "--zstd" if base.endswith(".zst") else ("-z" if base.endswith(".gz") else "")
            src = (f'printf "%s" "$BM_PW" | gpg --batch --pinentry-mode loopback --passphrase-fd 0 -d {shlex.quote(f)}'
                   if f.endswith(".gpg") else f"cat {shlex.quote(f)}")
            mpq = shlex.quote(mp)
            script = f"""set -o pipefail
# (the WHOLE tarball read first — a cut-off or damaged one is found before anything in the volume is touched)
list=$(mktemp); trap 'rm -f "$list"' EXIT
{src} | tar {dec} -t > "$list" 2>/dev/null || {{ echo "❌ Couldn't read the whole tarball (damaged, cut off, or a wrong passphrase?) — the volume wasn't touched"; exit 1; }}
first=$(head -n 1 "$list")
[ -n "$first" ] || {{ echo "❌ The tarball is empty — the volume wasn't touched"; exit 1; }}
# (whose data is it? This volume's folder when it's in there; else the one folder everything is in. Anything else — compose
# files, several folders, one of another volume — emptied the volume, put the wrong files in and said it went well)
own=$(grep -m1 -E {shlex.quote("(^|/)volumes/" + re.escape(name) + "/(_data/)?$")} "$list" || true)
[ -n "$own" ] && first="$own"
case "$first" in */) ;; *) echo "❌ This tarball holds files, not one volume's folder ($first) — the volume wasn't touched"; exit 1 ;; esac
if [ -z "$own" ] && awk -v f="$first" 'index($0, f) != 1 {{ bad=1; exit }} END {{ exit !bad }}' "$list"; then
    echo "❌ This tarball holds several folders, and none is this volume's — the volume wasn't touched. In it:"; cut -d/ -f1-6 "$list" | sort -u | head -n 10; exit 1
fi
strip=$(printf '%s' "${{first%/}}" | awk -F/ '{{print NF}}')
{('S=' + shlex.quote(os.path.join(default_dir, f'volume-{name}-before-restore-')) + '$(date +%Y%m%d-%H%M%S).tar.gz; mkdir -p ' + shlex.quote(default_dir) + '; ( umask 077; sudo -n tar -C ' + mpq + ' -czf - . > "$S" ) || { echo "❌ Could not save what is in it now — the volume was not touched"; rm -f "$S"; exit 1; }; echo ">>> What was in it is kept in $S"') if v.get('keep', True) else ':'}
echo ">>> The tarball holds $first — restoring its contents into "{mpq}
{'sudo -n find ' + mpq + ' -mindepth 1 -delete && echo ">>> Emptied the volume"' if v['wipe'] else ':'}
{src} | sudo -n tar {dec} -x -p --numeric-owner --strip-components="$strip" -C {mpq} "$first" || {{ echo "❌ restore failed"; exit 1; }}
echo ">>> ✅ Restored {name} — start its containers again."
"""
            env = dict(os.environ)
            if v["pw"]:
                env["BM_PW"] = v["pw"]
            self.app._confirm(f"Restore volume {name}?", ("⚠️ Everything in it is replaced by the tarball's "
                              "contents." if v["wipe"] else "Files from the tarball overwrite the ones with the same "
                              "name."), "Restore",
                              lambda: self.app._engine_restore_run(f"📥 Restoring {name}", ["bash", "-c", script], env),
                              "error")
        self.app.push_screen(bm.FormModal(f"📥 Restore volume {name}", fields, "Next ›", "warning"), go)

    # -- system
    def registry_login(self) -> None:
        self.app.push_screen(bm.FormModal("🔐 Log in to a registry", [
            {"kind": "note", "value": "Opens the terminal for the login (your password is typed there, not here). "
                                      "For ghcr.io use a GitHub token as the password."},
            {"kind": "input", "id": "reg", "label": "Registry (empty = Docker Hub):", "placeholder": "e.g. ghcr.io"}],
            "Log In ›", "primary"),
            lambda v: v is not None and self._terminal(self.eng.base + ["login"] + ([v["reg"]] if v["reg"] else []),
                                                       ">>> Registry login\n"))

    # -- container menu
    def container_menu(self) -> list:
        c = self._sel("ct", self.containers)
        if not c:
            return []
        n, running = c["name"], c["state"] == "running"
        items = []
        if running:
            items += [("⏹ Stop", lambda: self._run(f"Stop {n}", ["stop", n])),
                      ("🔁 Restart", lambda: self._run(f"Restart {n}", ["restart", n])),
                      ("🖥 Open a shell inside", lambda: self._terminal(
                          self.eng.base + ["exec", "-it", n, "sh", "-c",
                                           "command -v bash >/dev/null 2>&1 && exec bash || exec sh"],
                          f">>> Shell in {n} — type 'exit' to come back.\n"))]
        else:
            items.append(("▶ Start", lambda: self._run(f"Start {n}", ["start", n])))
        items += [("📜 Logs (last 300 lines)", lambda: self._text(f"📜 {n} — logs", ["logs", "--tail", "300", "-t", n])),
                  ("📡 Follow the logs live (Ctrl+C to stop)", lambda: self._terminal(
                      self.eng.base + ["logs", "-f", "--tail", "100", n], f">>> Live logs of {n} — Ctrl+C to stop.\n")),
                  ("🔍 Inspect (full settings)", lambda: self._text(f"🔍 {n}", ["inspect", n])),
                  ("🧑 Make the files it writes yours…", lambda: self.run_as_guide(c))]
        proj = c["labels"].get("com.docker.compose.project")
        if n in self.updates and proj:
            svc = c["labels"].get("com.docker.compose.service", "")
            s = next((x for x in self.stacks if x["name"] == proj), None)
            if s and svc:
                items.append(("⬆ Recreate with the newer image", lambda: self._managed(s, "Update", lambda: self._stack_cmd(
                    s, f"⬆ Updating {n}", "up", "-d", svc))))
        if running and re.search(r"postgres|pgvecto|mysql|mariadb", c.get("image", ""), re.I) and \
                hasattr(self.app, "_db_restore"):
            items.append(("🗄 Restore a database dump into it…", lambda: self.app._db_restore(n, list(self.eng.base))))
        items += [("💾 Back up its data (folders & volumes)…", lambda: self.backup_container(c)),
                  ("📋 Copy files into / out of it…", lambda: self.copy_files(c)),
                  ("🌐 Connect to / disconnect from a network…", lambda: self.net_connect(c))]
        if not proj:
            items.append(("🧩 Turn it into a compose stack…", lambda: self.to_compose(c)))
        items.append(("🗑 Remove…", lambda: self._remove_container(c)))
        return items

    def _remove_container(self, c: dict) -> None:
        n = c["name"]
        proj = c["labels"].get("com.docker.compose.project")
        self.app._confirm(f"Remove container {n}?",
                          (f"It's running — it will be stopped first.\n" if c["state"] == "running" else "")
                          + "Its named volumes are kept (only the container goes)."
                          + (f"\n\n⚠️ It belongs to the compose stack '{proj}': 'up' on that stack will create it "
                             "again." if proj else ""), "Remove", lambda: self._run(f"Remove {n}", ["rm", "-f", n]))

    # -- stacks
    def stack_menu(self) -> list:
        s = self._sel("st", self.stacks)
        if not s:
            return []
        nm = s["name"]
        mv = ([(f"📦 Outside the stacks folder — run by {s['managed_by']}: move it there…",
                lambda: self.move_stack(s))] if s.get("managed_by") else
              [(f"📦 Move it into the stacks folder ({self._saved_root()})…", lambda: self.move_stack(s))]) \
            if s in self.outside_root() else []
        if self.eng.name == "docker" and s.get("dir"):
            mv = mv + [("🔄 Move it to Podman (rootless) — checks first, the Docker copy kept…",
                        lambda: self._managed(s, "Move", lambda: self.move_to_podman(s)))]
        if s.get("down"):
            return mv + [("▶ Up (start / create everything)", lambda: self._managed(s, "Start", lambda: self._up(
                        s, f"▶ {nm} up", "up", "-d"))),
                    ("📝 Edit compose & .env (side by side)", lambda: self.edit_stack(s)),
                    ("💾 Back up the compose files / folder…", lambda: self.backup_stack(s)),
                    # (its files asked about first, as ▶ Up does: restored with compose.yaml alone, an override's volumes were left out)
                    ("♻ Restore the whole stack from a backup…", lambda: self._managed(s, "Restore", lambda: self._files_first(
                        s, lambda: self.app._stack_restore(s, list(self.eng.base), self._compose(s, lost_ok=True) or []),
                        "Restore"))),
                    ("✖ Forget (remove from this list — files aren't touched)", lambda: self._forget(s)),
                    ("🗑 Delete this stack…", lambda: self._managed(s, "Delete", lambda: self.delete_stack(s)))]
        return mv + [("▶ Up (start / create everything)", lambda: self._managed(s, "Start", lambda: self._stack_cmd(
                        s, f"▶ {nm} up", "up", "-d"))),
                ("📝 Edit compose & .env (side by side)", lambda: self.edit_stack(s)),
                ("💾 Back up the compose files / folder…", lambda: self.backup_stack(s)),
                ("♻ Restore the whole stack from a backup…", lambda: self._managed(s, "Restore", lambda: self.app._stack_restore(
                    s, list(self.eng.base), self._compose(s, lost_ok=True) or []))),
                ("🔁 Restart", lambda: self._stack_cmd(s, f"🔁 Restarting {nm}", "restart")),
                ("⬆ Update: pull newer images & recreate", lambda: self._managed(s, "Update", lambda: self._stack_update(s))),
                ("📜 Logs (last 200 lines per service)", lambda: self._stack_text(s, "logs", "--tail", "200", "-t")),
                ("🗑 Delete this stack…", lambda: self._managed(s, "Delete", lambda: self.delete_stack(s))),
                ("⏹ Down (stop & remove its containers)…", lambda: self.app._confirm(
                    f"Take '{nm}' down?", "Stops and removes the stack's containers and networks. Volumes and the "
                    "compose files are kept, so ▶ Up brings it back.", "Down",
                    lambda: self._stack_cmd(s, f"⏹ {nm} down", "down"), "warning"))]

    # -- 🔄 one stack from Docker to rootless Podman
    def move_to_podman(self, s: dict) -> None:
        def work() -> None:
            blockers, info = [], {}
            pod = shutil.which("podman")
            pcompose: list[str] = []
            if not pod:
                blockers.append("Podman isn't installed here.")
            else:
                if _podman_answer("ps", "-q")[0] != 0:
                    blockers.append("Podman doesn't answer as you (try `podman ps` in a terminal; after an update "
                                    "`podman system migrate` often fixes it).")
                # (podman-compose itself — never `podman compose`: it may hand over to Docker's own compose tool,
                # which talks to the DOCKER daemon unless told otherwise — the "move" would start it on Docker again)
                if shutil.which("podman-compose"):
                    pcompose = ["podman-compose"]
                else:
                    blockers.append("podman-compose isn't installed (`podman compose` alone may hand the work to "
                                    "Docker's compose tool — talking to Docker, not Podman).")
            names = [c["name"] for c in s.get("containers") or []]
            # (the owner's choice, round 6: a stack that isn't running isn't moved — after the move there'd be nothing
            # to check it against, and "worked" could not be told from "never came up". Start it under Docker first.)
            # (one that's partly down is fine: a finished one-time step — an init or migrate service — isn't expected to
            # run; what runs now must run under Podman)
            if not any(c.get("state") == "running" for c in s.get("containers") or []):
                blockers.append("This stack isn't running under Docker. Start it there first — the move checks that "
                                "what runs now comes up under Podman, and can't tell that for a stack that's stopped.")
            infos = (self.eng.inspect(*names) if names else []) or []
            # (one that didn't come back: its folders and volumes aren't known — Podman would start it on empty ones)
            silent = sorted(set(names) - {str(i.get("Name") or "").lstrip("/") for i in infos})
            if silent:
                blockers.append(f"Couldn't ask {self.eng.name} about {', '.join(silent)} — what they keep, and where, isn't known. Try again.")
            try:
                unpriv = int(open("/proc/sys/net/ipv4/ip_unprivileged_port_start").read().strip())
            except (OSError, ValueError):
                unpriv = 1024
            info = podman_move_check(s, infos, os.getuid(), str(bm.HOME), unpriv)
            if pod:
                rc, txt = _podman_answer("ps", "-a", "--format", "{{.Names}}")
                if rc != 0:
                    blockers.append("Podman couldn't list its containers, so whether these names are free isn't known.")
                clash = sorted(set(txt.split() if rc == 0 else []) & set(names))   # (services with their own container_name)
                if clash:
                    blockers.append(f"Podman already has container(s) called {', '.join(clash)}.")
                if podman_stack_services(s["name"], running_only=False):   # (podman-compose names them proj_svc_1)
                    blockers.append(f"Podman already has a stack called {s['name']}.")
            info["blockers"] = blockers + info["blockers"]
            self.app.call_from_thread(self._podman_plan, s, info, pcompose, names)
        self.app.run_worker(work, thread=True, group=f"{self.p}-op")

    def _podman_plan(self, s: dict, info: dict, pcompose: list[str], names: list[str]) -> None:
        nm = s["name"]
        if info["blockers"]:
            self.app._result(f"🔄 {nm} can't move to Podman yet", False, "\n".join(
                [f"• {b}" for b in info["blockers"]] + ["", "Nothing was changed."]))
            return
        me = f"{os.getuid()}:{os.getgid()}"
        steps = ["1. Write down who owns every file in its folders, as an undo script (before anything changes)",
                 "2. Stop the Docker copy and set its restart to 'no' (so a reboot never starts it next to the "
                 "Podman one) — its containers, images and settings are kept",
                 (f"3. Give its folders to you (sudo chown -R {me}): {', '.join(info['folders'])}" if info["folders"]
                  else "3. (no folders to give to you)"),
                 "4. Start it with Podman (images are pulled first: that can take a while)",
                 "5. Check every container runs — if not: the Podman copy is taken down, the Docker copy started "
                 "again, and the undo script shown"] + \
            (["6. Turn on Podman's restart-after-reboot service (podman-restart)"] if info["restart"] else [])
        text = (f"Moves '{nm}' to rootless Podman — one stack, run as you.\n\n" + "\n".join(steps) +
                ("\n\n" + "\n".join(f"ℹ️ {n}" for n in info["notes"]) if info["notes"] else "") +
                "\n\nThe Docker copy stays until you remove it (Docker page › this stack › ⏹ Down). Every command "
                "runs in the terminal, where you see it.")
        self.app._confirm(f"🔄 Move {nm} to Podman?", text, "Move It",
                          lambda: self._podman_run(s, info, pcompose, names), "error")

    def _podman_run(self, s: dict, info: dict, pcompose: list[str], names: list[str]) -> None:
        nm, uid, gid = s["name"], os.getuid(), os.getgid()
        if info["folders"] and not self.app._prime_sudo():
            return

        def prep() -> None:
            try:
                undo = record()
            except Exception as e:  # noqa: BLE001 — (an error in a worker ends the whole app)
                self.app.call_from_thread(self.app._result, f"🔄 {nm}", False, "Couldn't write down who owns its files "
                                          f"(needed for the undo script) — nothing was changed.\n\n{e}")
                return
            # (outside the try: from here on things do change — an error there must never be called "nothing was changed")
            if undo:
                self.app.call_from_thread(self._podman_steps, s, info, pcompose, names, undo)

        def record() -> str:
            """The undo script's path, '' when it couldn't be made (said)."""
            owners: list[tuple[str, str]] = []
            for d in info["folders"]:
                r = subprocess.run(["sudo", "-n", "find", d, "-printf", "%U:%G\\0%p\\0"], capture_output=True,
                                   timeout=1800)
                if r.returncode != 0 or not r.stdout:   # (no record, no undo: nothing is changed)
                    self.app.call_from_thread(self.app._result, f"🔄 {nm}", False,
                                              f"Couldn't record who owns the files in {d} (needed for the undo "
                                              "script) — nothing was changed.\n\n" +
                                              r.stderr.decode("utf-8", "replace")[-400:])
                    return ""
                parts = r.stdout.decode("utf-8", "surrogateescape").split("\0")
                owners += list(zip(parts[0::2], parts[1::2]))
            mdir = bm.CONFIG_DIR / "podman-moves"
            mdir.mkdir(parents=True, exist_ok=True, mode=0o700)
            undo = mdir / f"{re.sub(r'[^A-Za-z0-9_.-]', '_', nm)}-undo-{time.strftime('%Y-%m-%d_%H-%M-%S')}.sh"
            fd = os.open(undo, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
            # (names as find gave them, also the bytes that aren't UTF-8: old photos, files from Windows)
            with os.fdopen(fd, "w", encoding="utf-8", errors="surrogateescape") as fh:
                fh.write(podman_undo_script(owners, uid, gid, info["folders"]))
            return str(undo)
        self.app.run_worker(prep, thread=True, group=f"{self.p}-op")

    def _podman_up_cmd(self, s: dict, pcompose: list[str], *args: str) -> list[str]:
        # (from the stack's folder: podman-compose has no --project-directory — its relative paths, ./data and
        # .env, are read from where it runs)
        cmd = list(pcompose) + ["-p", s["name"]]
        for f in [x for x in s["files"].split(",") if x]:
            cmd += ["-f", f]
        return ["sh", "-c", 'cd "$1" && shift && exec "$@"', "sh", s["dir"]] + cmd + list(args)

    def _podman_steps(self, s: dict, info: dict, pcompose: list[str], names: list[str], undo: str) -> None:
        nm = s["name"]
        stop = self._compose(s, "stop")
        if not stop:
            return
        steps = [stop, self.eng.base + ["update", "--restart", "no", *names]]
        if info["folders"]:
            steps.append(["sudo", "chown", "-R", f"{os.getuid()}:{os.getgid()}", *info["folders"]])
            s["_moved_folders"] = True
        steps.append(self._podman_up_cmd(s, pcompose, "up", "-d"))
        ok = self.app._run_terminal_steps(steps, f"🔄 Moving '{nm}' from Docker to Podman (undo script: {undo}).")
        self.app.run_worker(lambda: self._podman_verify(s, info, pcompose, names, undo, ok), thread=True,
                            group=f"{self.p}-op")

    def _podman_verify(self, s: dict, info: dict, pcompose: list[str], names: list[str], undo: str,
                       ran: bool) -> None:
        nm = s["name"]
        steps_ok = ran   # (did the terminal steps succeed? — not: no wait for a stack that was never started)
        # (what ran under Docker must run under Podman; a one-shot service that had exited isn't expected to)
        ran = stack_services([c for c in s.get("containers") or [] if c.get("state") == "running"])
        want = ran   # (only running stacks are moved — move_to_podman refuses the rest)
        missing = sorted(want)
        for _ in range(20 if steps_ok else 0):        # (up to ~40 s for everything to come up)
            missing = services_missing(want, podman_stack_services(nm, running_only=bool(ran)))
            if ran and not missing:
                break
            time.sleep(2)
        if not steps_ok:
            missing = missing or ["the move's steps didn't all finish"]
        if steps_ok and ran and not missing:
            extra = ""
            if info["restart"]:
                rc = subprocess.run(["systemctl", "--user", "enable", "--now", "podman-restart.service"],
                                    capture_output=True, text=True).returncode
                lg = subprocess.run(["loginctl", "enable-linger", os.environ.get("USER", "")],
                                    capture_output=True, text=True).returncode
                extra = ("\n\nIt comes back after a reboot (podman-restart is on" +
                         (", and your user's services start without a login)." if lg == 0 else
                          ") — but only after you log in: `loginctl enable-linger` didn't work as you; run "
                          "`sudo loginctl enable-linger $USER` once.") if rc == 0 else
                         "\n\n⚠️ podman-restart couldn't be turned on — it won't come back after a reboot until "
                         "you start it: `systemctl --user enable --now podman-restart.service`.")
            moves = self.app.state.setdefault("podman_moves", {})
            moves[nm] = {"when": time.time(), "undo": undo, "folders": info["folders"]}
            bm.save_state(self.app.state)
            bm.log_activity("Containers", f"Moved {nm} from Docker to Podman", undo)
            self.app.call_from_thread(self.app._result, f"🔄 {nm} runs on Podman now", True,
                                      (f"All {len(names)} container(s) run under Podman, as you. " if ran else
                                       "Nothing was running under Docker, so its containers are set up under Podman "
                                       "but weren't checked running — start it there when you want it. ") +
                                      "The Docker copy is "
                                      "stopped and won't start on its own; remove it when you're happy (Docker page › "
                                      f"this stack › ⏹ Down).\n\nUndo script (who owned what): {undo}" + extra +
                                      ("\n\n" + "\n".join(f"ℹ️ {n}" for n in info["notes"]) if info["notes"] else ""))
            return
        # (it didn't come up: back the way it was — Podman's copy down, Docker's restart settings as they were (compose
        # doesn't notice a `docker update` — tested), then Docker's copy started)
        # (back the way it was: the old owners too, before Docker starts it — an image that runs as its own user may
        # not start on folders that are now yours)
        back = [self._podman_up_cmd(s, pcompose, "down")] + \
            ([["sudo", "sh", undo]] if s.get("_moved_folders") else []) + \
            [self.eng.base + ["update", "--restart", pol, n] for n, pol in sorted((info.get("policies") or {}).items())
             if n in names] + [self._compose(s, "up", "-d") or []]
        self.app.call_from_thread(self._podman_rollback, s, back, undo, missing, want)

    def _podman_rollback(self, s: dict, back: list[list[str]], undo: str, missing: list[str],
                         want: dict[str, int] | None = None) -> None:
        # (each step on its own: Podman's copy failing to come down must never keep Docker's from starting again)
        intro = (f"🔄 '{s['name']}' didn't start under Podman ({', '.join(missing) or 'the move stopped'}) — putting "
                 "it back on Docker.")
        for i, b in enumerate([b for b in back if b]):
            self.app._run_terminal_steps([b], intro if i == 0 else "")

        def check() -> None:   # (said only when Docker really runs it again — `up` returning 0 isn't that)
            down = sorted(want or {})
            for _ in range(15):
                have: dict[str, int] = {}
                rc, txt = bm._run_quiet(self.eng.base + ["ps", "--filter", f"label=com.docker.compose.project={s['name']}",
                                                         "--format", '{{.Label "com.docker.compose.service"}}'], timeout=30)
                for sv in txt.split() if rc == 0 else []:
                    have[sv] = have.get(sv, 0) + 1
                down = services_missing(want or {}, have)
                if not down:
                    break
                time.sleep(2)
            self.app.call_from_thread(
                self.app._result, f"🔄 {s['name']}: back on Docker", False,
                ("The Docker copy runs again, with its restart setting " +
                 ("and its folders' owners " if s.get("_moved_folders") else "") + "as they were." if not down else
                 f"⚠️ Putting it back didn't finish — not running under Docker: {', '.join(down)}. Check the Docker "
                 "page (▶ Up starts it with its own settings).") +
                (f"\n\nWho owned what before the move: {undo} (run with sudo sh if the owners weren't put back)"
                 if s.get("_moved_folders") else ""))
            self.app.call_from_thread(self.refresh, True)
        self.app.run_worker(check, thread=True, group=f"{self.p}-op")

    # -- stacks we've seen stay listed after ▶ Down (their folder is remembered)
    def _known(self) -> dict:
        return self.app.state.setdefault("compose_stacks", {}).setdefault(self.eng.name, {})

    def _managed(self, s: dict, what: str, fn) -> None:
        """Up / Update / Restore / Delete on a stack its manager runs from inside a container: done there, normally —
        from here its relative paths resolve differently (the app could come back on another data folder) and the
        manager loses track of it. Said, then a typed "I agree" to do it anyway."""
        if not s.get("managed_by"):
            fn()
            return
        m = s["managed_by"]
        self.app._confirm(f"⚠ {s['name']} is run by {m}", f"{s['name']} is run by {m} from inside its container. "
                          f"{what} it in {m} instead. Done from here, compose would read its files from this computer's "
                          f"path ({s['dir']}) rather than {m}'s ({s.get('label_dir') or '?'}): paths like ./data can "
                          "point to another folder, so the app could come back on different data, and "
                          f"{m} may lose track of the stack.", f"{what} it from here anyway", fn, "error")

    def _with_known(self, live: list[dict]) -> list[dict]:
        known, changed = self._known(), False
        for s in live:
            rec = {"dir": s["dir"], "files": s["files"]}
            if s.get("managed_by"):
                rec.update(managed_by=s["managed_by"], label_dir=s.get("label_dir", ""))
            k = known.get(s["name"]) or {}
            if s.get("dir_missing") and not s.get("dir_ambiguous") and k.get("dir") and os.path.isdir(k["dir"]) and \
                    k.get("label_dir", k["dir"]) == s["dir"]:
                # (a refresh that couldn't map it — inspect failed — never overwrites the real folder found before;
                # only while the stack still names the same place, and that folder is still there)
                s["dir"], s["files"] = k["dir"], k.get("files", "")
                s.pop("dir_missing", None)
                if k.get("managed_by"):
                    s["managed_by"], s["label_dir"] = k["managed_by"], k.get("label_dir", "")
                continue
            if s["dir"] and known.get(s["name"]) != rec:
                known[s["name"]] = rec
                changed = True
        names = {s["name"] for s in live}
        out = list(live)
        for n, k in known.items():
            if n not in names:
                out.append({"name": n, "dir": k["dir"], "files": k.get("files", ""), "containers": [], "running": 0,
                            "down": True, **({"managed_by": k["managed_by"], "label_dir": k.get("label_dir", "")}
                                             if k.get("managed_by") else {})})
        if changed:
            bm.save_state(self.app.state)
        return sorted(out, key=lambda s: s["name"])

    def _remember(self, name: str, folder: str, files: str) -> None:
        self._known()[name] = {"dir": folder, "files": files}
        bm.save_state(self.app.state)

    def _stack_files(self, s: dict) -> list[str]:
        fs = [x for x in (s.get("files") or "").split(",") if x]
        if not fs and s.get("dir"):
            f = find_compose_file(s["dir"])
            fs = [f] if f else []
        return fs

    # -- editor
    def edit_stack(self, s: dict, path: str = "") -> None:
        files = self._stack_files(s)
        if not files and not path:
            self.app._result("📝 Edit", False, f"No compose file found for '{s['name']}' in {s['dir'] or '?'} "
                             f"(looked for {', '.join(COMPOSE_NAMES)}).")
            return
        if len(files) > 1 and not path:
            self.app.push_screen(bm.FormModal(f"📝 {s['name']} uses {len(files)} compose files", [
                {"kind": "select", "id": "f", "label": "Edit which one?", "options": [(f, f) for f in files],
                 "value": files[0]}], "Edit", "primary"), lambda v: v and self.edit_stack(s, v["f"]))
            return
        path = path or files[0]
        env_path = os.path.join(s.get("dir") or os.path.dirname(path), ".env")
        c, ce = read_text(path, strict=True)
        e, ee = read_text(env_path, strict=True)
        if (c is None and ce == "permission") or (e is None and ee == "permission"):
            if not self.app._prime_sudo():
                self.app._result("📝 Edit", False, "These files are only readable by root, and sudo wasn't given.")
                return
            c, ce = read_text(path, strict=True)
            e, ee = read_text(env_path, strict=True)
        if NOT_UTF8 in (ce, ee):
            # (shown with the odd characters swapped for �, it would have been saved like that: a password changed unsaid)
            self.app._result("📝 Edit", False, f"{path if ce == NOT_UTF8 else env_path} holds characters that aren't "
                             "UTF-8 (a special letter saved the old way, for example in a password). Edited here, they'd "
                             "be changed for good, so it isn't opened. Save it as UTF-8 in another editor first; "
                             "nothing was changed.")
            return
        if c is None or e is None:
            self.app._result("📝 Edit", False, f"Couldn't read {path if c is None else env_path}: {ce or ee}")
            return
        self.app.push_screen(ComposeEditor(self, s, path, c, env_path, e, files),
                             lambda _r: self.refresh(True))

    def _stack_binds(self, s: dict) -> list[tuple[str, str]] | None:
        """(service, host path) of every bind mount the stack's containers have; [] when it has none made; None when the
        engine didn't answer."""
        names = [c.get("name", "") for c in s.get("containers") or [] if c.get("name")]
        if not names:
            return []
        info = self.eng.inspect(*names)
        if info is None:
            return None
        out = []
        for c in info:
            lab = (c.get("Config") or {}).get("Labels") or {}
            svc = lab.get("com.docker.compose.service") or lab.get("io.podman.compose.service") or ""
            out += [(svc, m["Source"]) for m in c.get("Mounts") or [] if m.get("Type") == "bind" and m.get("Source")]
        return out

    def other_files(self, s: dict, current: str = "") -> None:
        """📂 The stack's other settings files: what its containers have mounted from inside its folder."""
        if not s.get("dir"):
            self.app._result("📂 Other files", False, f"Where {s['name']}'s folder is isn't known, so its files can't be listed.")
            return
        self.app.set_status(f"📂 Looking for {s['name']}'s settings files…")

        def work() -> None:
            binds = self._stack_binds(s)
            skip = set(self._stack_files(s)) | {os.path.join(s["dir"], ".env")}
            files = stack_settings_files(s["dir"], binds or [], skip)
            self.app.call_from_thread(self._pick_other_file, s, files, binds is None, current)
        self.app.run_worker(work, thread=True, group="cm-other-files")

    def _pick_other_file(self, s: dict, files: list[dict], unasked: bool, current: str) -> None:
        self.app.set_status("")
        if not files:
            self.app._result("📂 Other files", True, f"{s['name']}'s containers use no other settings files from its folder "
                             f"({s['dir']}) — only the compose file and .env, which the editor already shows."
                             + (f"\n\n({self.eng.name} didn't answer, so the whole folder was looked through.)" if unasked else ""))
            return
        opts = [(("🔒 " if e["locked"] else "") + e["rel"] + (f" — {', '.join(e['services'])}" if e["services"] else "")
                 + (f" — not opened here: {e['locked']}" if e["locked"] else ""), e["rel"]) for e in files]
        first = next((e["rel"] for e in files if not e["locked"] and e["rel"] != current), files[0]["rel"])
        note = ("Files the stack's containers have mounted from its folder (databases, logs and big files are left out). "
                "Each is checked before it's saved, and the version before is kept.")
        if unasked:
            note += f" {self.eng.name} didn't answer, so the whole folder is listed, and no container can be restarted from here."

        def go(v) -> None:
            if v:
                self.open_other_file(s, next(e for e in files if e["rel"] == v["f"]))
        self.app.push_screen(bm.FormModal(f"📂 {s['name']}: its other settings files", [
            {"kind": "note", "value": note},
            {"kind": "select", "id": "f", "label": "Open:", "options": opts, "value": first}], "Open", "primary"), go)

    def open_other_file(self, s: dict, e: dict) -> None:
        if e["locked"]:
            self.app._result("🔒 " + e["rel"], False, f"{e['path']} holds {e['locked']}. It isn't opened here: shown on the "
                             "screen, a key can be read over your shoulder or kept in the terminal's scrollback, and a "
                             "changed byte breaks it. The program that made it looks after it.")
            return
        text, err = read_text(e["path"], strict=True)
        if text is None and err == "permission" and self.app._prime_sudo():
            text, err = read_text(e["path"], strict=True)
        if err == NOT_UTF8:
            self.app._result("📝 Edit", False, f"{e['path']} holds characters that aren't UTF-8. Edited here, they'd be "
                             "changed for good, so it isn't opened; nothing was changed.")
            return
        if text is None:
            self.app._result("📝 Edit", False, f"Couldn't read {e['path']}: " + ("it's only readable by root, and sudo "
                             "wasn't given." if err == "permission" else err))
            return
        self.app.push_screen(StackFileEditor(self, s, e, text))

    def open_folder(self) -> None:
        def chosen(folder) -> None:
            if not folder:
                return
            f = find_compose_file(folder)
            if not f:
                self.app._result("📂 Open", False, f"No compose file in {folder} (looked for "
                                 f"{', '.join(COMPOSE_NAMES)}). ➕ New Stack creates one.")
                return
            s = next((x for x in self.stacks if x["dir"] == folder), None)
            if s:
                self.edit_stack(s)
                return
            envp = os.path.join(folder, ".env")
            over = find_override_file(folder)
            texts = [read_text(x) for x in (f, envp, over) if x]
            if any(err == "permission" for _t, err in texts) and self.app._prime_sudo():
                texts = [read_text(x) for x in (f, envp, over) if x]
            if any(t is None for t, _err in texts):
                self.app._result("📂 Open", False, f"Couldn't read the compose file or .env in {folder} — only root may, or it's "
                                 "damaged. They say the stack's name and files, so nothing was added.")
                return
            env = texts[1][0] or ""
            # (what `docker compose` itself goes by in that folder: the files and the name in .env, an override file)
            listed, pname = env_setting(env, "COMPOSE_FILE"), env_setting(env, "COMPOSE_PROJECT_NAME")
            if listed and os.path.normpath(os.path.join(folder, listed)) != os.path.normpath(f):
                self.app._result("📂 Open", False, f"This stack's .env names the files it's made of (COMPOSE_FILE={listed}). From "
                                 f"here it would be started with {os.path.basename(f)} alone — parts missing (volumes, ports, "
                                 "whole services) — so it wasn't added. Start it once by hand, in its folder, with "
                                 f"`{self.eng.name} compose up -d`: then it's listed here with all its files.")
                return
            if listed:
                over = ""       # (a file list given there: compose adds no override of its own)
            if pname and not re.fullmatch(r"[a-z0-9][a-z0-9_-]*", pname):
                self.app._result("📂 Open", False, f"This stack's .env gives it the name '{pname}' (COMPOSE_PROJECT_NAME), which "
                                 "can't be used from here: a name is small letters, digits, - and _. Under another name it "
                                 "would start on new, empty volumes, so it wasn't added.")
                return
            name = re.sub(r"[^a-z0-9_-]", "", os.path.basename(folder.rstrip("/")).lower()) or "stack"
            # (the name its own file gives it — Immich's does: under another one, compose makes new, empty volumes. The
            # override file is read last, and .env goes before both)
            for t in [texts[0][0]] + ([texts[2][0]] if over else []):
                own = re.search(r"(?m)^name:\s*[\"']?([a-z0-9][a-z0-9_-]*)[\"']?\s*(#.*)?$", t or "")
                if own:
                    name = own.group(1)
            name = pname or name
            taken = next((x for x in self.stacks if x["name"] == name and x.get("dir") and
                          os.path.realpath(x["dir"]) != os.path.realpath(folder)), None)
            if taken:      # (Save & Apply would have replaced that one's containers)
                self.app._result("📂 Open", False, f"There's already a stack called '{name}', in {taken['dir']}. Two stacks of one "
                                 f"name replace each other's containers: rename this folder, or write another name: line at the "
                                 f"top of {f}.")
                return
            files = f"{f},{over}" if over else f
            self._remember(name, folder, files)
            s = {"name": name, "dir": folder, "files": files, "containers": [], "running": 0, "down": True}
            self.refresh(True)
            if over:
                self.app.notify(f"{name} is made of two files, read in this order: {os.path.basename(f)}, then "
                                f"{os.path.basename(over)}.", timeout=12)
            self.edit_stack(s)
        self.app.push_screen(bm.FolderBrowserModal(bm.LOCAL_SOURCE, "Local disk", self._stacks_root() or str(bm.HOME),
                                                   title="📂 The folder with the compose file"), chosen)

    def _saved_root(self) -> str:
        """The stacks folder you chose (one subfolder per stack), if you did."""
        return (self.app.state.get("stacks_root") or {}).get(self.eng.name, "")

    def _stacks_root(self) -> str:
        """The stacks folder you chose — or, until you do, the folder most of the stacks live in (e.g. ~/docker with
        one subfolder per stack), if there is one."""
        return self._saved_root() or self._guessed_root()

    def _guessed_root(self) -> str:
        """The folder most of the stacks live in, if there is one."""
        dirs = [s["dir"] for s in self.stacks if s.get("dir")]
        parents: dict[str, int] = {}
        for d in dirs:
            parents[os.path.dirname(d.rstrip("/"))] = parents.get(os.path.dirname(d.rstrip("/")), 0) + 1
        best = max(parents.items(), key=lambda kv: kv[1], default=("", 0))
        return best[0] if best[1] >= 2 or (best[1] == 1 and len(dirs) == 1) else ""

    def _compose_name(self) -> str:
        """The file name the existing stacks use (docker-compose.yml, compose.yaml…), so new ones match."""
        counts: dict[str, int] = {}
        for st in self.stacks:
            for f in self._stack_files(st):
                b = os.path.basename(f)
                if b in COMPOSE_NAMES:
                    counts[b] = counts.get(b, 0) + 1
        return max(counts.items(), key=lambda kv: kv[1])[0] if counts else "compose.yaml"

    @staticmethod
    def _inside(path: str, root: str) -> bool:
        return bool(path and root) and (os.path.realpath(path).rstrip("/") + "/").startswith(
            os.path.realpath(root).rstrip("/") + "/")

    def outside_root(self) -> list[dict]:
        """Stacks whose folder isn't directly in the stacks folder (root/<stack>)."""
        root = self._saved_root()
        if not root:
            return []
        rr = os.path.realpath(root).rstrip("/")
        return [s for s in self.stacks if s.get("dir") and not s.get("dir_missing") and
                os.path.dirname(os.path.realpath(s["dir"]).rstrip("/")) != rr]

    def choose_root(self, first: bool = False) -> None:
        """Ask for the stacks folder: one folder holding every compose stack, one subfolder each."""
        guess = self._stacks_root() or str(bm.HOME / "stacks")
        n_out = len([s for s in self.stacks if s.get("dir") and
                     os.path.dirname(os.path.realpath(s["dir"]).rstrip("/")) != os.path.realpath(guess).rstrip("/")])

        def validate(v) -> str | None:
            r = os.path.expanduser((v.get("root") or "").strip())
            if not os.path.isabs(r):
                return "Use a full path, e.g. /srv/stacks or ~/stacks."
            rr = os.path.realpath(r)
            if rr in ("/", os.path.realpath(str(bm.HOME))):
                return "Pick a folder of its own (e.g. ~/stacks), not / or your whole home folder."
            if any(rr == x or rr.startswith(x + "/") for x in ("/etc", "/usr", "/bin", "/sbin", "/lib", "/lib64",
                                                               "/boot", "/proc", "/sys", "/dev", "/run", "/tmp",
                                                               "/var/lib/docker", "/var/lib/containers")):
                return f"{rr} is a system folder: pick one of your own (e.g. /srv/stacks or ~/stacks)."
            if os.path.exists(r) and not os.path.isdir(r):
                return f"{r} is a file."
            return None

        def go(v) -> None:
            st = self.app.state
            if not v:
                if first:
                    st.setdefault("stacks_root_asked", {})[self.eng.name] = True
                    bm.save_state(st)
                    self.app.set_status("No stacks folder for now — ☰ Actions › 🧩 Compose stacks › 📁 sets one.")
                return
            r = os.path.realpath(os.path.expanduser(v["root"].strip()))
            try:
                os.makedirs(r, exist_ok=True)
            except OSError as e:
                self.app._result("📁 Stacks folder", False, f"Couldn't create {r}: {e.strerror}. Create it yourself "
                                 f"(e.g. sudo mkdir -p {r} && sudo chown $USER: {r}) and choose it again.")
                return
            st.setdefault("stacks_root", {})[self.eng.name] = r
            st.setdefault("stacks_root_asked", {})[self.eng.name] = True
            bm.save_state(st)
            self.refresh(True)
            out = self.outside_root()
            inside = len([x for x in self.stacks if x.get("dir")]) - len(out)
            msg = (f"New stacks go into {r}/<name>/. " +
                   (f"{len(out)} stack(s) live elsewhere — they're marked 📦 in the list; Enter on one › 📦 Move it "
                    "into the stacks folder. Until then a backup of this folder doesn't hold them." if out
                    else "Every stack you have already lives there."))
            self.app._menu_fns(f"📁 Stacks folder: {r}", [
                (f"💾 Protect it now: back up the whole stacks folder (it holds {inside} of your "
                 f"{len([x for x in self.stacks if x.get('dir')])} stacks)…",
                 lambda: self._backup_scan(f"{self.eng.name}-stacks",
                                           [(f"The stacks folder: {r}", "root", [r])])),
                (f"✅ Done — {msg}", lambda: None)])
        self.app.push_screen(bm.FormModal("📁 Where do your compose stacks live?", [
            {"kind": "note", "value":
                "Keep every compose stack in ONE folder, one subfolder per stack:\n"
                "  /srv/stacks/jellyfin/compose.yaml   (+ .env, ./data)\n"
                "  /srv/stacks/immich/compose.yaml\n\n"
                "Why: one folder to back up holds every stack's compose file, settings and data; one place to find "
                "everything; and a rebuilt computer gets it all back from one restore (docker compose up -d in each "
                "subfolder). Keep each stack's data next to its compose file (./data), not scattered around."
                + (f"\n\n{n_out} of your stacks live somewhere else now: you can move each one in afterwards."
                   if n_out else "")},
            {"kind": "input", "id": "root", "label": "The stacks folder (created if it doesn't exist):",
             "value": guess}], "Use this folder", "success", validate), go)

    def _backup_sources(self) -> list[tuple[str, list[str]]]:
        """Every backup's sources (restic, borg/kopia/tar, Backrest plans, syncs): (its name, its folders)."""
        st = self.app.state
        out = [(f"restic job {j['name']}", bm.job_sources(j)) for j in st.get("restic_jobs", [])]
        out += [(f"{j.get('engine', 'borg')} job {j['name']}", bm.job_sources(j)) for j in st.get("backup_jobs", [])]
        for j in st.get("backrest_jobs", []):
            try:
                paths = [p for d in bm.br_dests(j) for p in bm.br_live_paths(d)]
            except Exception:
                paths = list(j.get("paths") or [])
            out.append((f"plan {j.get('name', '?')}", paths))
        out += [(f"sync {j.get('label') or j.get('id')}",
                 [j.get("source", "")] + [d for d in bm.sync_dests(j) if d.startswith("/")]) for j in st.get("syncs", [])]
        return out

    def _compose_env(self, d: str) -> dict:
        """Run compose from the stack's folder (${PWD} in a compose file is the folder compose runs FROM)."""
        return {**os.environ, "PWD": d}

    def _resolved_paths(self, s: dict, proj: str, env: str) -> tuple[list[str] | None, str]:
        """Every host path the stack uses, as compose itself resolves it (bind mounts, build contexts, secrets,
        configs — ~, $HOME, ${PWD}, ../ and .env values included; every profile), run from proj as its folder, then
        each service's settings ("env:" lines: what env files set). (None, why) if it can't."""
        cmd = list(self.eng.compose) + ["-p", s["name"], "--project-directory", proj, "--profile", "*"]
        for f in self._stack_files(s):
            cmd += ["-f", f]
        cmd += ["--env-file", env if os.path.exists(env) else "/dev/null", "config", "--format", "json"]
        try:
            r = subprocess.run(cmd, capture_output=True, text=True, timeout=60, cwd=proj,
                               env=self._compose_env(proj))
            if r.returncode != 0:
                return None, (r.stderr or r.stdout).strip()[-300:]
            d = json.loads(r.stdout)
        except (OSError, subprocess.TimeoutExpired, ValueError) as e:
            return None, str(e)
        out = []
        for sv in (d.get("services") or {}).values():
            for v in sv.get("volumes") or []:
                if isinstance(v, dict) and v.get("type") == "bind" and v.get("source"):
                    out.append(v["source"])
            b = sv.get("build")
            if isinstance(b, dict) and b.get("context") and "://" not in b["context"]:
                out.append(b["context"])
            for e in sv.get("env_file") or []:
                out.append(e.get("path", "") if isinstance(e, dict) else e)
        for top in ("secrets", "configs"):
            for x in (d.get(top) or {}).values():
                if isinstance(x, dict) and x.get("file"):
                    out.append(x["file"])
        for v in (d.get("volumes") or {}).values():      # (a "local" volume bound to a folder through driver_opts)
            o = (v or {}).get("driver_opts") or {}
            if isinstance(o, dict) and "bind" in str(o.get("o", "")) and o.get("device"):
                out.append(o["device"])
        out += [f"svc:{n}" for n in sorted(d.get("services") or {})]
        for name, sv in sorted((d.get("services") or {}).items()):   # (env files are merged into "environment")
            envd = sv.get("environment") or {}
            for k, v in sorted(envd.items() if isinstance(envd, dict) else []):
                out.append(f"env:{name}:{k}={v}")
        return out, ""

    def _mounted_now(self, name: str) -> list[str] | None:
        """The host folders the stack's existing containers REALLY have mounted (whatever .env, override or shell
        they were made with)."""
        ids = self._project_containers(name)
        if not ids:
            return [] if ids is not None else None
        try:
            r = subprocess.run(list(self.eng.base) + ["inspect", *ids], capture_output=True, text=True, timeout=60)
            info = json.loads(r.stdout) if r.returncode == 0 else None
        except (OSError, subprocess.TimeoutExpired, ValueError):
            info = None
        if info is None:
            return None
        return [m["Source"] for c in info for m in (c.get("Mounts") or []) if m.get("Type") == "bind" and m.get("Source")]

    def _services_of(self, name: str, all_: bool) -> list[str] | None:
        """The compose services of the project's containers (running ones, or all with all_), as JSON — what docker
        and podman both print. None if it can't be told."""
        try:
            r = subprocess.run(list(self.eng.base) + ["ps"] + (["-a"] if all_ else []) +
                               ["--filter", f"label=com.docker.compose.project={name}", "--format", "json"],
                               capture_output=True, text=True, timeout=60)
        except (OSError, subprocess.TimeoutExpired):
            return None
        if r.returncode != 0:
            return None
        txt = r.stdout.strip()
        try:
            rows = json.loads(txt) if txt.startswith("[") else [json.loads(x) for x in txt.splitlines() if x.strip()]
        except ValueError:
            return None
        out = set()
        for c in rows:
            lab = c.get("Labels") or {}
            if isinstance(lab, str):
                lab = _labels_from_string(lab)
            if lab.get("com.docker.compose.service"):
                out.add(lab["com.docker.compose.service"])
        return sorted(out)

    def _running_services(self, name: str) -> list[str] | None:
        return self._services_of(name, False)

    def _project_containers(self, name: str) -> list[str] | None:
        try:
            r = subprocess.run(list(self.eng.base) + ["ps", "-a", "-q", "--filter",
                                                      f"label=com.docker.compose.project={name}"],
                               capture_output=True, text=True, timeout=60)
        except (OSError, subprocess.TimeoutExpired):
            return None
        return r.stdout.split() if r.returncode == 0 else None

    def move_stack(self, s: dict) -> None:
        """Move a stack's folder into the stacks folder: taken down, moved (same disk: a rename, nothing copied),
        started again from there under the SAME project name (its named volumes and networks stay its own), and
        checked. Compose itself says, first, where every path would point from the new place; anything that would
        point somewhere else stops it before anything is touched. A failed start moves it back."""
        root = self._saved_root()
        src = os.path.realpath(s.get("dir") or "")
        if not self.eng.compose:
            self._compose(s)            # (says compose isn't installed)
            return
        if s.get("managed_by"):
            self.app._result("📦 Move", False, f"{s['name']} is run by {s['managed_by']} (from inside its container). "
                             f"Move it in {s['managed_by']} — moving its folder from here would make it lose track "
                             "of the stack.")
            return
        if not root or not src or not os.path.isdir(src):
            self.app._result("📦 Move", False, "Choose a stacks folder first, and the stack's folder must exist.")
            return
        dst = os.path.join(root, os.path.basename(src))
        self.app.set_status(f"📦 Checking whether {s['name']} can be moved…")

        def precheck() -> None:
            why = []
            if os.path.islink((s.get("dir") or "").rstrip("/")):
                why.append(f"{s['dir']} is a link to {src}. Move the real folder by hand (and remove the link), then "
                           "📂 Open it.")
            if os.path.islink(dst) and os.path.realpath(dst) == src:
                try:
                    os.unlink(dst)          # (our own check's link, left by a crash: not "a stack already there")
                except OSError:
                    pass
            if os.path.exists(dst) or os.path.islink(dst):
                why.append(f"{dst} exists already.")
            if self._share_folder(s):
                why.append(f"{', '.join(self._share_folder(s))} use(s) the same folder: it would be moved from under them.")
            if self._inside(root, src):
                why.append("The stacks folder is inside this stack's folder.")
            try:
                if os.stat(src).st_dev != os.stat(root).st_dev:
                    why.append(f"{src} is on another disk than {root}. Moving would copy all its data (and files only "
                               "root can read), which can't be checked from here. Do it by hand: stop it, sudo rsync "
                               f"-aHAX {src}/ {dst}/, then 📂 Open {dst}, start it, and delete the old folder once it "
                               "works.")
            except OSError as e:
                why.append(f"Can't look at it: {e.strerror}.")
            for d in (src, os.path.dirname(src), root):
                if not os.access(d, os.W_OK):
                    why.append(f"You can't write in {d} (needed to move the folder): sudo chown it to you, or sudo "
                               "mv it by hand, then 📂 Open it.")
            try:
                hlp = subprocess.run(list(self.eng.compose) + ["--help"], capture_output=True, text=True, timeout=30)
                ok_flag = "--project-directory" in (hlp.stdout + hlp.stderr)
            except (OSError, subprocess.TimeoutExpired):
                ok_flag = False
            if not ok_flag:
                why.append(f"This {self.eng.name} compose ({' '.join(self.eng.compose)}) can't be told the folder to "
                           "start a stack from (--project-directory), so it can't be started again from the new place. "
                           "Move it by hand: down, mv the folder, then 📂 Open it there and ▶ Up.")
            hits = []
            if not why:
                # (where would every path point from the new place? compose resolves them — ~, $HOME, ../, .env —
                # once as it is, once as if moved: a link at the new place stands in for the folder meanwhile)
                env = os.path.join(src, ".env")
                before, err = self._resolved_paths(s, src, env)
                after, err2 = None, ""
                if before is not None:
                    try:
                        os.symlink(src, dst)
                        after, err2 = self._resolved_paths(s, dst, env)
                    except OSError as e:
                        err2 = e.strerror
                    finally:
                        if os.path.islink(dst):
                            os.unlink(dst)
                if before is None:
                    why.append(f"Compose couldn't read the stack, so where its paths point can't be checked: {err}")
                elif after is None:
                    why.append("From the new place, compose couldn't read the stack (a file it needs would be "
                               f"missing there — e.g. one reached with ../): {err2}")
                elif len(before) != len(after):
                    why.append("Compose reads the stack differently from the new place.")
                else:
                    def moved(x: str) -> str:      # (a path as it should be after the move)
                        return dst + x[len(src):] if self._inside(x, src) else x
                    for a, b in zip(before, after):
                        if a.startswith(("env:", "svc:")):
                            # (settings from env files: the same after the move, but for the folder itself — the
                            # folder's own path only, not /x/immich-data next to /x/immich)
                            if b != re.sub(re.escape(src) + r"(?=/|$|[:;,\s\"'])", lambda _m: dst, a):
                                hits.append(f"{a[4:]}  →  would be {b[4:]}")
                            continue
                        ra = os.path.realpath(a) if os.path.exists(a) else a
                        if b.startswith(dst.rstrip("/") + "/") or b == dst:
                            rb = moved(os.path.realpath(b)) if os.path.exists(b) else b   # (through the stand-in link)
                        else:
                            rb = os.path.realpath(b) if os.path.exists(b) else b
                        if os.path.normpath(rb) != os.path.normpath(moved(ra)):
                            hits.append(f"{a}  →  would be {b}")
                    # (what the existing containers REALLY mount — made with another .env, an override, another
                    # shell — must be what compose says too, or the restart from the new place would differ)
                    cfg_svcs = {x[4:] for x in before if x.startswith("svc:")}
                    have = self._services_of(s["name"], True) or []
                    orphans = sorted(set(have) - cfg_svcs)
                    if orphans:
                        why.append(f"Containers of services that aren't in the compose file any more: "
                                   f"{', '.join(orphans)}. Remove them first ({' '.join(self.eng.compose)} -p "
                                   f"{s['name']} down --remove-orphans, or ⏹ Down and delete them), then move it.")
                    real = self._mounted_now(s["name"])
                    if real is None and s.get("containers"):
                        why.append("Couldn't look at what the stack's containers have mounted.")
                    known_paths = {os.path.normpath(os.path.realpath(x) if os.path.exists(x) else x)
                                   for x in before if not x.startswith(("env:", "svc:"))}
                    for m in real or []:
                        rm_ = os.path.normpath(os.path.realpath(m) if os.path.exists(m) else m)
                        if rm_ not in known_paths and self._inside(rm_, src):
                            hits.append(f"{m}  (mounted by a container now, but not in what compose says from here)")
                    if hits:
                        why.append("These paths would point somewhere else after the move (the stack would start on "
                                   "an empty folder there). Write them as ./… inside the stack's folder, or as full "
                                   "paths outside it:\n  " + "\n  ".join(hits[:8]))
            now = self._project_containers(s["name"])
            self.app.call_from_thread(self._move_ask, s, src, dst, root, why, now)
        self.app.run_worker(precheck, thread=True, group=f"{self.p}-move")

    def _move_ask(self, s: dict, src: str, dst: str, root: str, why: list[str], now: list[str] | None) -> None:
        self.app.set_status("")
        if why:
            self.app._result("📦 Can't move it safely", False, "\n\n".join(why))
            return
        exist = bool(now) if now is not None else bool(s.get("containers"))
        body = (f"Move {s['name']} from\n  {src}\ninto\n  {dst}\n\n" +
                ("Its containers are taken down (stopped and removed — volumes and files are kept), the folder is "
                 "moved, and " + ("it's started again from there — a short outage. " if s.get("running") else
                                  "it stays down until you ▶ Up. ") if exist else "It has no containers: it's only "
                                                                                  "moved. ") +
                "Same disk, so nothing is copied. It keeps its project name, so its named volumes and networks stay "
                "its own. Compose checked that every path points to the same place from there. If it doesn't start "
                "from the new place, it's moved back and started as before.")
        def work() -> None:
            try:
                work_()
            except Exception as e:       # (a compose that hangs, a binary gone…: said, with where things stand)
                where = dst if os.path.isdir(dst) else src if os.path.isdir(src) else "?"
                self.app.call_from_thread(self.app._result, "📦 Move", False,
                                          f"The move stopped with an error ({e}). The stack's folder is now {where}; "
                                          "check it with ▶ Up / 📜 Logs.")
                self.app.call_from_thread(self.refresh, True)

        def compose(d: str, fl: list[str], *a: str) -> tuple[int, str]:
            cmd = list(self.eng.compose) + ["-p", s["name"], "--project-directory", d, "--profile", "*"]
            for f in fl:
                cmd += ["-f", f]
            r = subprocess.run(cmd + list(a), capture_output=True, text=True, timeout=900, cwd=d,
                               env=self._compose_env(d))
            return r.returncode, (r.stdout + r.stderr).strip()[-600:]

        def work_() -> None:
            log = []
            old = [src.rstrip("/") + "/", (s.get("dir") or "").rstrip("/") + "/"]
            files = []
            for f in self._stack_files(s):
                hit = next((o for o in old if o != "/" and f.startswith(o)), "")
                files.append(dst + "/" + f[len(hit):] if hit else f)
            again = self._project_containers(s["name"])          # (started meanwhile? then it isn't "only moved")
            if again and not exist:
                self.app.call_from_thread(self.app._result, "📦 Move", False, f"{s['name']} has containers now (it "
                                          "was started meanwhile) — nothing was changed. Try the move again.")
                return
            svcs = self._running_services(s["name"])     # (exactly what ran is started again — profiles too)
            start = bool(svcs)                            # (what runs NOW — the list may be minutes old)
            unknown = svcs is None and bool(s.get("running"))
            svcs = svcs or []
            if exist or again:
                rc, out = compose(src, self._stack_files(s), "down")
                if rc != 0:
                    self.app.call_from_thread(self.app._result, "📦 Move", False,
                                              f"Couldn't take it down — nothing was moved.\n{out}")
                    return
                log.append("taken down")
            try:
                os.rename(src, dst)
            except OSError as e:
                note = "."
                if start:
                    rc2, _o = compose(src, self._stack_files(s), "up", "-d", *svcs)
                    note = " and started again." if rc2 == 0 else " — and it DIDN'T start again: ▶ Up it."
                elif exist:
                    note = " (down: ▶ Up brings it back)."
                self.app.call_from_thread(self.app._result, "📦 Move", False,
                                          f"Couldn't move the folder ({e.strerror}) — it's where it was{note}")
                return
            log.append(f"moved to {dst}")
            if start:
                rc, out = compose(dst, files, "up", "-d", *svcs)
                if rc != 0:
                    try:
                        os.rename(dst, src)
                        rc2, _o = compose(src, self._stack_files(s), "up", "-d", *svcs)
                        back = ("moved back and started as before" if rc2 == 0 else
                                "moved back — but it didn't start there either: ▶ Up it, and look at its logs")
                    except OSError as e:
                        back = f"COULDN'T move it back ({e.strerror}) — it's in {dst}; start it there by hand"
                    self.app.call_from_thread(self.app._result, "📦 Move", False,
                                              f"It didn't start from {dst}, so it was {back}.\n{out}")
                    return
                log.append("started")
            if unknown:
                log.append("left down (which of its services ran couldn't be read — ▶ Up starts it)")
            known = self._known()
            known.pop(s["name"], None)
            self._remember(s["name"], dst, ",".join(files))
            bm.log_activity("Docker", f"Stack {s['name']} moved into the stacks folder", f"{src} → {dst}")
            lost = [n for n, srcs in self._backup_sources()
                    if any(x and (self._inside(src, x) or self._inside(x, src)) for x in srcs)
                    and not any(x and (self._inside(dst, x) or self._inside(x, dst)) for x in srcs)]
            self.app.call_from_thread(self.app._result, "📦 Moved", True,
                                      f"{s['name']}: " + ", ".join(log) + "." + (" Check it works (its web page, "
                                      "its logs)." if start else "") +
                                      (f"\n\n⚠️ These backups covered its old folder (or a folder in it) and now "
                                       f"miss it: {', '.join(lost)}. Point them at {dst} (or add {root}); 💾 Back Up "
                                       "Compose Files › the stacks folder › add it to an existing job." if lost else ""))
            self.app.call_from_thread(self.refresh, True)
        self.app._confirm(f"📦 Move {s['name']} into the stacks folder?", body, "Move it",
                          lambda: self.app.run_worker(work, thread=True, group=f"{self.p}-move"),
                          "error" if exist else "warning",
                          footer="Its files are moved, not changed; a start that fails moves it back.")

    def new_stack(self) -> None:
        root = self._stacks_root() or str(bm.HOME / "docker")
        tz = os.environ.get("TZ") or ""
        if not tz:
            try:
                tz = os.path.realpath("/etc/localtime").split("zoneinfo/", 1)[1]
            except (IndexError, OSError):
                tz = "UTC"

        def in_use(folder: str) -> bool:
            """Somebody's files are there already: never written over. (Said.)"""
            why = (f"{folder} already has a compose file — use 📂 Open instead." if find_compose_file(folder) else
                   f"{folder} already has a .env file (settings and passwords) but no compose file — move it away first, "
                   "or pick another name." if os.path.lexists(os.path.join(folder, ".env")) else "")
            if why:
                self.app._result("➕ New Stack", False, why)
            return bool(why)

        def go(v) -> None:
            if not v:
                return
            name = v["name"]
            folder = os.path.join(os.path.expanduser(v["parent"]), name)
            if in_use(folder):
                return
            image = v['image'] or 'nginx:latest'
            self._with_plan(image, lambda plan: finish(v, name, folder, image, plan))

        def finish(v, name, folder, image, plan) -> None:
            if in_use(folder):       # (asked again: pulling the image may have taken minutes)
                return
            who = "".join(f"\n{ln}" for ln in run_as_compose_lines(plan))
            if who and plan["how"] == "user":   # (not every image starts as a plain user: yours to switch on)
                who = ("\n    # take the # off the next line so the files it writes are yours (a backup running as you "
                       "can read them);\n    # if it then won't start (\"permission denied\" in its logs), the image "
                       "needs root: put the # back" + who.replace("\n    user:", "\n    # user:"))
            elif who:
                who = "\n    # runs as you, so the files it writes are yours (a backup running as you can read them)" + who
            penv = "".join(f"\n      - {k}={x}" for k, x in plan["env"].items())
            if penv:
                penv = "\n      # the app inside runs as you: its files are yours" + penv
            try:
                os.makedirs(folder, exist_ok=True)
                os.makedirs(os.path.join(folder, "data"), exist_ok=True)   # (made by you: Docker would make it root's)
                cf = os.path.join(folder, self._compose_name())
                with open(cf, "w", encoding="utf-8") as fh:
                    fh.write(f"""services:
  {name}:
    image: {image}
    container_name: {name}
    restart: unless-stopped{who}
    # ports:
    #   - "8080:80"          # host:container — keep the quotes
    environment:
      - TZ=${{TZ:-UTC}}{penv}
    volumes:
      - ./data:/data         # a folder next to this file, so a backup of the folder includes it
""")
                fd = os.open(os.path.join(folder, ".env"), os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
                with os.fdopen(fd, "w") as fh:
                    fh.write(f"# Variables used in the compose file as ${{NAME}}\nTZ={tz}\n")
            except OSError as e:
                self.app._result("➕ New Stack", False, f"Couldn't create {folder}: {e.strerror}")
                return
            self._remember(name, folder, cf)
            s = {"name": name, "dir": folder, "files": cf, "containers": [], "running": 0, "down": True}
            self.refresh(True)
            self.edit_stack(s)

        def validate(v) -> str | None:
            if not re.match(r"^[a-z0-9][a-z0-9_-]*$", v["name"]):
                return "Use lower-case letters, digits, - and _ (start with a letter or digit)."
            if v["name"] in self._known() or any(x.get("name") == v["name"] for x in self.stacks):
                return f"A stack called {v['name']} exists already: starting this one would replace its containers. Choose another name."
            if not os.path.isabs(os.path.expanduser(v["parent"])):
                return "The folder must be a full path."
            return None
        self.app.push_screen(bm.FormModal("➕ New compose stack", [
            {"kind": "note", "value": f"Creates <folder>/<name>/{self._compose_name()} and a .env (named like your "
                                      "other stacks), then opens them in the editor. Nothing starts until you ▶ Up "
                                      "(or Save & Apply)."},
            {"kind": "input", "id": "name", "label": "Stack name:", "placeholder": "e.g. jellyfin"},
            {"kind": "input", "id": "image", "label": "Image (you can change it in the editor):",
             "placeholder": "e.g. jellyfin/jellyfin:latest"},
            {"kind": "input", "id": "parent", "label": "Create it in:", "value": root}],
            "Create & Edit", "success", validate), go)

    # -- backups
    def backup_stack(self, s: dict) -> None:
        files = self._stack_files(s)
        env = os.path.join(s["dir"], ".env") if s.get("dir") else ""
        just = files + ([env] if env and os.path.exists(env) else [])
        root = self._stacks_root()
        scopes = []
        if just:
            scopes.append((f"Only the compose file(s) + .env ({len(just)} file(s))", "files", just))
        if s.get("dir"):
            scopes.append((f"The stack's whole folder: {s['dir']}", "dir", [s["dir"]]))
        if root and root != s.get("dir"):
            n = sum(1 for x in self.stacks if os.path.dirname((x.get("dir") or "").rstrip("/")) == root)
            scopes.append((f"The folder with all your stacks: {root} ({n} stack(s))", "root", [root]))
        if not scopes:
            self.app._result("💾 Back up", False, "This stack's folder isn't known, so there's nothing to back up.")
            return
        self._backup_scan(s["name"], scopes)

    def backup_all(self) -> None:
        if not self.ready:
            self.refresh(True)
            return
        def here(path: str) -> bool:
            """On this computer? (One path that isn't made tar fail, and nothing was saved. What only root can look at
            may well be there: kept.)"""
            try:
                os.lstat(path)
            except (FileNotFoundError, NotADirectoryError):
                return False
            except OSError:
                pass
            return True
        allf: list[str] = []
        unseen: list[str] = []          # (.env files nobody but root can tell are there)
        lost_files, lost_dirs, n_files = [], [], 0      # (stacks whose file / folder isn't here: a manager's, or deleted)
        for s in self.stacks:
            fs = self._stack_files(s)
            got = [f for f in fs if here(f)]
            if len(got) < len(fs) or not fs:
                lost_files.append(s["name"])
            if s.get("dir") and not here(s["dir"]):
                lost_dirs.append(s["name"])
            envp = os.path.join(s["dir"], ".env") if s.get("dir") else ""
            if envp and os.path.exists(envp):
                got.append(envp)
            elif envp and here(envp) and not os.path.lexists(envp):
                unseen.append(envp)     # (its folder is closed to you: named in the list, a missing one makes tar fail)
            n_files += bool(got)
            allf += got
        allf = list(dict.fromkeys(allf))
        without = lambda names: f" — WITHOUT {', '.join(names)}" if names else ""  # noqa: E731
        scopes = []
        if allf:
            scopes.append((f"Every stack's compose file(s) + .env ({len(allf)} files from {n_files} stacks)" +
                           without(lost_files), "files", allf))
        root = self._stacks_root()
        if root:
            have = len([x for x in self.stacks if x.get("dir") and self._inside(x["dir"], root)])
            scopes.append((f"The stacks folder: {root} (holds {have} of your {len(self.stacks)} stacks)", "root",
                           [root]))
        dirs = sorted({s["dir"] for s in self.stacks if s.get("dir") and here(s["dir"])})
        if dirs and (not root or any(os.path.dirname(d.rstrip("/")) != root for d in dirs)):
            scopes.append((f"Every stack's whole folder ({len(dirs)} folders)" + without(lost_dirs), "dirs", dirs))
        lost = list(dict.fromkeys(lost_files + lost_dirs))
        if not scopes:
            self.app._result("💾 Back up", False, "No compose stacks found yet (📂 Open a Compose Folder adds one)." if not lost
                             else f"None of these stacks' files are on this computer: {', '.join(lost)}.")
            return
        said = [] if not lost else [
            f"⚠️ Left out: {', '.join(lost)} — their compose file or folder isn't (all) on this computer. They're "
            "kept by another program (Portainer keeps its own: back those up there), or were deleted "
            "(then ✖ Forget takes them off the list)."]
        if unseen:
            said.append(f"⚠️ Only root can look into these folders, so a .env there (settings and passwords) is not in the list of "
                        f"files: {', '.join(os.path.dirname(x) for x in unseen)}. Pick the whole folders to have it in too.")
        self._backup_scan(f"{self.eng.name}-stacks", scopes, "\n\n".join(said))

    def _backup_scan(self, label: str, scopes: list, left_out: str = "") -> None:
        def work() -> None:
            info = {}
            for _l, key, paths in scopes:
                size, unreadable = 0, False
                tenv, shut = {**os.environ, "LC_ALL": "C"}, "Permission denied"
                for p in paths:      # (a place you can't even look into, like /var/lib/docker/volumes: root's)
                    try:
                        os.lstat(p)
                    except PermissionError:
                        unreadable = True
                    except OSError:
                        pass
                hidden = unreadable
                try:
                    r = subprocess.run(["du", "-scb", *paths], capture_output=True, text=True, errors="replace", timeout=30,
                                       env=tenv)
                    hidden = hidden or shut in r.stderr
                    size = int((r.stdout.strip().splitlines() or ["0"])[-1].split()[0])
                except (subprocess.TimeoutExpired, ValueError, OSError):
                    size = -1
                try:
                    r = subprocess.run(["find", *paths, "!", "-readable", "-print", "-quit"],
                                       capture_output=True, text=True, errors="replace", timeout=30, env=tenv)
                    unreadable = unreadable or bool(r.stdout.strip()) or shut in r.stderr
                except (subprocess.TimeoutExpired, OSError):
                    pass
                info[key] = (-2 if hidden else size, unreadable or hidden)
            self.app.call_from_thread(self._backup_form, label, scopes, info, left_out)
        self.app.set_status("💾 Measuring what would be backed up…")
        self.app.run_worker(work, thread=True, group=f"{self.p}-bk")

    def _backup_form(self, label: str, scopes: list, info: dict, left_out: str = "") -> None:
        def sz(n: int) -> str:
            if n == -2:
                return "size unknown"
            if n < 0:
                return "size unknown (took too long to measure)"
            for u in ("B", "KB", "MB", "GB", "TB"):
                if n < 1024:
                    return f"{n:.0f} {u}" if u == "B" else f"{n:.1f} {u}"
                n /= 1024
            return f"{n:.1f} PB"
        opts = [(f"{l} — {sz(info[k][0])}" + (" — some files only root can read" if info[k][1] else ""), k)
                for l, k, _p in scopes]
        st = self.app.state
        jobs = [(f"restic:{j['name']}") for j in st.get("restic_jobs", [])] + \
               [f"{j.get('engine', 'borg')}:{j['name']}" for j in st.get("backup_jobs", [])]
        hows = [("📦 A tarball now — save a .tar.zst (optionally encrypted) to a folder, USB drive or remote", "tar")]
        if jobs:
            hows.append((f"🛡 Add it to one of your existing backup jobs ({len(jobs)})", "job"))
        hows += [("🆕 A new scheduled Restic backup job", "new-restic"),
                 ("🆕 A new scheduled Tar archive job", "new-tar"),
                 ("🆕 A new scheduled Borg backup job", "new-borg"),
                 ("🆕 A new scheduled Kopia backup job", "new-kopia"),
                 ("🔁 A new rclone sync job (copy to a remote or folder — folders only)", "sync-rclone"),
                 ("🔁 A new rsync job (copy to a folder or SSH host — folders only)", "sync-rsync")]
        fields = [
            {"kind": "select", "id": "what", "label": "What to back up:", "options": opts, "value": opts[0][1]},
            {"kind": "select", "id": "how", "label": "How:", "options": hows, "value": "tar"},
            {"kind": "note", "value": "[dim]🔑 .env files usually hold passwords — keep copies encrypted, or in an "
                                      "encrypted backup (restic / borg / kopia always are).[/dim]"},
        ]
        if left_out:
            fields.insert(0, {"kind": "note", "value": left_out})
        if any(k in ("dir", "root", "dirs", "data", "vol") for _l, k, _p in scopes):
            fields.append({"kind": "note", "value": "[dim]⚠️ Database files (Postgres, MariaDB…) inside these folders "
                                                    "can't be copied safely while the container runs. For a backup "
                                                    "job, add a dump in its 🗄 Pre-backup Steps (🔍 Detect Databases "
                                                    "finds them).[/dim]"})

        def validate(v) -> str | None:
            # (backup jobs and syncs take folders: a job of single files failed at every run, and adding them to an
            # existing job broke that whole job)
            if v["what"] == "files" and v["how"] != "tar":
                return ("Backup jobs and syncs take folders — pick the stack's folder above, or a 📦 tarball now for "
                        "just the files.")
            return None

        def go(v) -> None:
            if not v:
                return
            paths = next(p for _l, k, p in scopes if k == v["what"])
            needs_root = info[v["what"]][1]
            how = v["how"]
            warn = (" ⚠️ Some of these files only root may read, and this job runs as you: it would leave them out. Give "
                    "yourself the right to read them first, or use a tarball made with sudo instead.") if needs_root else ""
            if warn and (how == "job" or how.startswith("sync-")):      # (the others say it in their form)
                self.app.notify(warn.strip(), timeout=20)
            if how == "tar":
                self._tar_form(label, paths, needs_root)
            elif how == "job":
                self._pick_job(paths, jobs)
            elif how == "new-restic":
                self.app.push_screen(bm.ResticJobModal(prefill={
                    "_new": True, "name": bm.sanitize_slug(f"{label}-compose"), "source": paths[0], "sources": paths,
                    "pre_steps": [], "schedule": "*-*-* 02:30:00"},
                    notice="Prefilled with the compose stack's files — pick the repository and Save." + warn),
                    lambda r: r and self.app._save_restic_entry(r))
            elif how.startswith("new-"):
                eng = how[4:]
                self.app._open_backup_job_modal(eng, prefill={"name": bm.sanitize_slug(f"{label}-compose"),
                                                              "source": paths[0], "sources": paths},
                                                notice="Prefilled with the compose stack's files — pick where it "
                                                       "goes and Save." + warn)
            else:
                self.app._open_sync_editor(prefill={"tool": "rsync" if how == "sync-rsync" else "rclone",
                                                    "source": paths[0], "mode": "copy",
                                                    "label": f"{label} compose backup"})
                if len(paths) > 1:
                    self.app.notify(f"A sync job copies one folder — {paths[0]} is filled in; add one job per folder "
                                    "for the others.", timeout=10)
        self.app.set_status("")
        self.app.push_screen(bm.FormModal(f"💾 Back up {label}", fields, "Next ›", "success", validate), go)

    def _pick_job(self, paths: list[str], jobs: list[str]) -> None:
        st = self.app.state

        def covered(srcs: list[str]) -> bool:
            return all(any((p.rstrip("/") + "/").startswith(x.rstrip("/") + "/") for x in srcs) for p in paths)
        opts = []
        for j in st.get("restic_jobs", []):
            srcs = bm.job_sources(j)
            opts.append((f"🛡 restic · {j['name']} → {j.get('repo', '')}" + ("  (already covers this)" if covered(srcs)
                                                                            else ""), f"restic:{j['name']}"))
        for j in st.get("backup_jobs", []):
            e = j.get("engine", "borg")
            opts.append((f"🛡 {e} · {j['name']} → {j.get('repo', '')}" + ("  (already covers this)"
                                                                       if covered(bm.job_sources(j)) else ""),
                         f"{e}:{j['name']}"))

        def go(v) -> None:
            if not v:
                return
            eng, name = v["job"].split(":", 1)
            job = next((j for j in (st.get("restic_jobs", []) if eng == "restic" else st.get("backup_jobs", []))
                        if j["name"] == name and (eng == "restic" or j.get("engine", "borg") == eng)), None)
            if not job:
                return
            old = bm.job_sources(job)
            if covered(old):
                self.app._result("🛡 " + name, True, "This job already backs up those files (they're inside one of "
                                 "its folders) — nothing to add.")
                return
            # a folder of the job that sits inside the new one is replaced by it (otherwise it'd be saved twice)
            kept = [x for x in old if not any((x.rstrip("/") + "/").startswith(p.rstrip("/") + "/") for p in paths)]
            new = kept + [p for p in paths if p not in kept]
            note = (f"Added {', '.join(paths)} to the folders below" +
                    (f" (replacing {', '.join(x for x in old if x not in kept)}, which is inside it)"
                     if len(kept) < len(old) else "") + " — check and Save.")
            pf = dict(job, sources=new, source=new[0])
            if eng == "restic":
                self.app.push_screen(bm.ResticJobModal(existing=job, prefill=pf, notice=note),
                                     lambda r: r and self.app._save_restic_entry(r))
            else:
                self.app._open_backup_job_modal(eng, existing=job, prefill=pf, notice=note)
        self.app.push_screen(bm.FormModal("🛡 Add to which backup job?", [
            {"kind": "note", "value": "Opens the job's editor with the files added, so you can check before saving. "
                                      "(Backrest-imported plans aren't listed — edit those on the Restic page.)"},
            {"kind": "select", "id": "job", "label": "Job:", "options": opts, "value": opts[0][1]}],
            "Open Editor ›", "primary"), go)

    def _tar_form(self, label: str, paths: list[str], needs_root: bool) -> None:
        st = self.app.state
        default_dir = str(bm.HOME / "backupmanager-compose-backups")
        src_opts = [("💻 This computer / USB drive", bm.LOCAL_SOURCE)] + [
            (f"☁️ {r['name']} ({r.get('type', '')})", r["name"]) for r in self.app.remotes_list]
        last = st.get("compose_backup_dest") or {}
        chosen: dict[str, str] = {}
        if last.get("src") in [v for _l, v in src_opts]:
            chosen[last["src"]] = last.get("folder", "")

        def default_folder(src: str) -> str:
            return default_dir if src == bm.LOCAL_SOURCE else "backupmanager-compose-backups"

        def browse(modal) -> None:
            src = modal.collect().get("src") or bm.LOCAL_SOURCE
            if src != bm.LOCAL_SOURCE and not self.app.require_dep_ids(["rclone"], "Browse a remote"):
                return

            def picked(path) -> None:
                if path is not None:
                    chosen[src] = path
                    modal.set_status("browse", f"→ {bm.source_location(src, path)}")
            self.app.push_screen(bm.FolderBrowserModal(src, "Local disk" if src == bm.LOCAL_SOURCE else src,
                                                       chosen.get(src) or (default_dir if src == bm.LOCAL_SOURCE else ""),
                                                       title="📂 Save the tarball in…"), picked)
        first = last.get("src") if last.get("src") in [v for _l, v in src_opts] else bm.LOCAL_SOURCE
        fields = [
            {"kind": "select", "id": "src", "label": "Save to:", "options": src_opts, "value": first},
            {"kind": "button", "id": "browse", "label": "📂 Browse for the folder…",
             "status": f"→ {bm.source_location(first, chosen.get(first) or default_folder(first))}",
             "on_press": browse},
            {"kind": "select", "id": "enc", "label": "Encryption:", "value": "gpg",
             "options": [("🔒 Encrypt with a passphrase (AES-256 via gpg) — recommended: .env holds passwords", "gpg"),
                         ("No encryption", "none")]},
            {"kind": "input", "id": "pw1", "label": "Passphrase (needed to open it — don't lose it):", "password": True},
            {"kind": "input", "id": "pw2", "label": "Passphrase again:", "password": True},
            {"kind": "checkbox", "id": "sudo", "value": needs_root,
             "label": "Read root-only files with sudo — some files here are only readable by root" if needs_root
             else "Read root-only files with sudo"},
        ]

        def validate(v) -> str | None:
            if v["enc"] == "gpg":
                if len(v["pw1"]) < 8:
                    return "Use a passphrase of at least 8 characters."
                if v["pw1"] != v["pw2"]:
                    return "The two passphrases don't match."
            return None

        def go(v) -> None:
            if not v:
                return
            src = v.get("src") or bm.LOCAL_SOURCE
            folder = chosen.get(src) or default_folder(src)
            if src != bm.LOCAL_SOURCE and not self.app.require_dep_ids(["rclone"], "Upload the tarball"):
                return
            if v["enc"] == "gpg" and not self.app.require_dep_ids(["gpg"], "Encrypt the tarball"):
                return
            if v.get("sudo") and not self.app._prime_sudo():
                self.app._result("📦 Tarball", False, "sudo wasn't given, so root-only files can't be read.")
                return
            st["compose_backup_dest"] = {"src": src, "folder": folder}
            bm.save_state(st)
            self._tar_run(label, paths, src, folder, v["pw1"] if v["enc"] == "gpg" else "", bool(v.get("sudo")))
        self.app.push_screen(bm.FormModal(f"📦 Tarball of {label}", fields, "Create Tarball", "success", validate), go)

    def _tar_run(self, label: str, paths: list[str], src: str, folder: str, pw: str, sudo: bool) -> None:
        def work() -> None:
            dest = folder
            if src != bm.LOCAL_SOURCE:
                ok, err, loc = bm.ensure_remote_folder(bm.source_location(src, folder))
                if not ok:
                    self.app.call_from_thread(self.app._result, "📦 Tarball", False,
                                              f"Couldn't reach / create {bm.source_location(src, folder)}: {err}")
                    return
                dest = loc
            self.app.call_from_thread(self._tar_launch, label, paths, src, dest, pw, sudo)
        self.app.run_worker(work, thread=True, group=f"{self.p}-bk")

    def _tar_launch(self, label: str, paths: list[str], src: str, dest: str, pw: str, sudo: bool) -> None:
        import socket
        zst = bool(shutil.which("zstd"))
        name = f"{re.sub(r'[^A-Za-z0-9_.-]', '_', label)}-{socket.gethostname()}-{time.strftime('%Y-%m-%d_%H%M%S')}" \
               f".tar.{'zst' if zst else 'gz'}"
        local = src == bm.LOCAL_SOURCE
        work_dir = dest if local else str(bm.CONFIG_DIR / "tmp")
        rels = " ".join(shlex.quote(p.lstrip("/")) for p in paths)
        S = "sudo -n " if sudo else ""
        script = f"""set -uo pipefail
umask 077
mkdir -p {shlex.quote(work_dir)} || exit 1
final={shlex.quote(os.path.join(work_dir, name))}
out="$final.partial"      # (its real name only once it's whole)
echo ">>> Packing {len(paths)} item(s) into $out"
{S}tar {'--zstd' if zst else '-z'} -C / -cpf "$out" {rels}
rc=$?
if [ $rc -gt 1 ]; then echo "❌ tar failed (exit $rc)"; rm -f "$out"; exit $rc; fi
[ $rc -eq 1 ] && echo "⚠️ Some files changed while they were being read (normal for running containers)."
{'sudo -n chown "$(id -u):$(id -g)" "$out"' if sudo else ':'}
"""
        if pw:
            script += f"""echo ">>> Encrypting (AES-256)"
printf '%s' "$BM_PW" | gpg --batch --yes --pinentry-mode loopback --passphrase-fd 0 --symmetric \\
    --cipher-algo AES256 -o "$out.gpg" "$out" || {{ echo "❌ gpg failed"; rm -f "$out" "$out.gpg"; exit 1; }}
rm -f "$out"; out="$out.gpg"; final="$final.gpg"
"""
        if not local:
            script += f"""echo ">>> Uploading to "{shlex.quote(dest)}
rclone copyto --progress "$out" {shlex.quote(dest.rstrip('/') + '/')}"$(basename "$final")" || {{ rc=$?; rm -f "$out"; exit $rc; }}
rm -f "$out"
"""
        else:
            script += 'mv -- "$out" "$final" || { echo "❌ It couldn\'t be given its name: $out"; exit 1; }\n'
        script += f'echo ">>> ✅ Saved: "{shlex.quote(dest.rstrip("/") + "/")}"$(basename "$final")"\n'
        env = dict(os.environ)
        if pw:
            env["BM_PW"] = pw
        self.app._engine_restore_run(f"📦 Tarball of {label}", ["bash", "-c", script], env)

    def _stack_cmd(self, s: dict, title: str, *args: str) -> None:
        cmd = self._compose(s, *args)
        if cmd:
            self._progress(title, cmd)

    def _up(self, s: dict, title: str, *args: str) -> None:
        """Start a stack from what's written in its folder. One that's down and was remembered with less than
        `docker compose up` reads there (an override file, the project name or file list in its .env) would start without
        its volumes and ports, or on new, empty ones: asked first. One that runs has its files from its containers."""
        self._files_first(s, lambda: self._stack_cmd(s, title, *args))

    def _files_first(self, s: dict, go, verb: str = "Start") -> None:
        """Before ▶ Up or ♻ Restore of a stack that's down: what `docker compose` in its folder would read and this list
        doesn't know (an override file, the project name or file list in its .env) is asked about first. go() then reads
        s["files"] as it is after the answer."""
        files = [x for x in (s.get("files") or "").split(",") if x]
        d = s.get("dir") or ""
        if not s.get("down") or not d or len(files) != 1 or os.path.basename(files[0]) not in COMPOSE_NAMES or \
                os.path.realpath(os.path.dirname(files[0])) != os.path.realpath(d):
            go()
            return
        env = read_text(os.path.join(d, ".env"))[0] or ""
        own, listed = env_setting(env, "COMPOSE_PROJECT_NAME"), env_setting(env, "COMPOSE_FILE")
        over = find_override_file(d) if not listed else ""
        says = []
        if own and own != s["name"]:
            says.append(f"its .env names the stack {own} (COMPOSE_PROJECT_NAME), and here it's listed as {s['name']}. Started "
                        f"under this name, it gets new, empty named volumes — not {own}'s. To use that name: ✖ Forget it here, "
                        "then 📂 Open the folder again.")
        if listed and os.path.normpath(os.path.join(d, listed)) != os.path.normpath(files[0]):
            says.append(f"its .env names the files it's made of (COMPOSE_FILE={listed}), and from here it's started with "
                        f"{files[0]} alone: what the other files add (volumes, ports, services) would be missing.")

        def with_it() -> None:
            s["files"] = f"{files[0]},{over}"
            self._known().setdefault(s["name"], {"dir": d})["files"] = s["files"]
            bm.save_state(self.app.state)
            go()

        def files_ask() -> None:
            if not over:
                go()
                return
            b = os.path.basename(over)
            self.app._menu_fns(f"{s['name']}: there's a {b} next to its compose file", [
                (f"▶ {verb} it with {b} too — what `docker compose` in that folder does", with_it),
                (f"▶ {verb} it without {b} — its volumes, ports and services are left out", go),
                (f"✖ Don't {verb.lower()} it now", lambda: None)])
        if says:
            self.app._confirm(f"▶ {verb} {s['name']} like this?", "Started by hand in its folder, this stack would be another "
                              "one:\n\n" + "\n\n".join(f"• {x}" for x in says), f"{verb} It Anyway", files_ask, "warning")
        else:
            files_ask()

    # -- deleting a stack (its compose file + .env are kept for ↩ Bring Back a Removed Stack)
    def delete_stack(self, s: dict) -> None:
        def work() -> None:
            rc, out = self.eng.run("volume", "ls", "-q", "--filter", f"label=com.docker.compose.project={s['name']}")
            vols = out.split() if rc == 0 else None
            size = ""
            if s.get("dir") and os.path.isdir(s["dir"]):
                try:
                    r = subprocess.run(["du", "-sh", s["dir"]], capture_output=True, text=True, timeout=30)
                    size = r.stdout.split()[0] if r.stdout else ""
                except (subprocess.TimeoutExpired, OSError, IndexError):
                    size = ""
            self.app.call_from_thread(self._delete_form, s, vols, size)
        self.app.run_worker(work, thread=True, group=f"{self.p}-op")

    def _share_folder(self, s: dict) -> list[str]:
        """Other stacks whose folder is this one's too (one.yml and two.yml side by side)."""
        me = os.path.realpath(s.get("dir") or "/nonexistent")
        return [x["name"] for x in self.stacks if x["name"] != s["name"] and x.get("dir") and os.path.realpath(x["dir"]) == me]

    def _folder_ok_to_delete(self, d: str) -> str:
        """'' when the folder may be deleted, otherwise why not."""
        if not d or not os.path.isabs(d):
            return "its folder isn't known"
        rp = os.path.realpath(d)
        here = [x["name"] for x in self.stacks if x.get("dir") and os.path.realpath(x["dir"]) == rp]
        if len(here) > 1:
            return f"{len(here)} stacks share it ({', '.join(here)})"
        inside = mounts_inside(rp)
        if inside:      # (rm -rf goes into them: a NAS share or disk mounted in a stack's folder was emptied too)
            return (f"another disk or share is mounted inside it ({', '.join(inside[:3])}) and would be emptied too — "
                    "unmount it first")
        home = os.path.realpath(str(bm.HOME))
        if len(os.path.normpath(rp).split(os.sep)) < 3 or rp in ("/home", "/root", "/srv", "/opt", "/mnt", "/media"):
            return f"{rp} is too close to the top of the disk"
        if rp == home or home.startswith(rp.rstrip("/") + "/"):
            return f"{rp} is (or holds) your home folder"
        if rp in {os.path.realpath(x) for x in (self._saved_root(), self._guessed_root()) if x}:
            return f"{rp} is the folder that holds all your stacks"
        if any(os.path.realpath(x.get("dir") or "") != rp and
               (os.path.realpath(x.get("dir") or "/x") + "/").startswith(rp.rstrip("/") + "/") for x in self.stacks):
            return f"{rp} also holds other stacks"
        if not find_compose_file(rp) and not self._stack_files(next((x for x in self.stacks if x.get("dir") == d),
                                                                     {"dir": d})):
            return f"{rp} has no compose file — it doesn't look like this stack's folder"
        return ""

    def _delete_form(self, s: dict, vols: list[str] | None, size: str) -> None:
        files = [f for f in self._stack_files(s) if s.get("dir") and _inside(f, s["dir"])]   # (only its own folder's)
        env = os.path.join(s["dir"], ".env") if s.get("dir") else ""
        if env and os.path.exists(env) and not self._share_folder(s):     # (another stack's too: it stays)
            files.append(env)
        folder_problem = self._folder_ok_to_delete(s.get("dir", ""))
        running = sum(1 for c in s.get("containers", []) if c.get("state") == "running")
        opts = [("Take it down and delete its compose file(s) + .env — data folders and volumes are kept", "files")]
        if not folder_problem:
            opts.append((f"…and delete its whole folder {s['dir']}" + (f" ({size})" if size else "")
                         + " — including any data stored in it", "folder"))
        fields = [
            {"kind": "note", "value": f"[bold]{s['name']}[/bold] — {s.get('dir') or '?'}"
                                      + (f" — {running} container(s) running" if running else "")},
            {"kind": "select", "id": "what", "label": "Delete:", "options": opts, "value": "files"},
            {"kind": "note", "value": "Files deleted: " + (", ".join(files) if files else "(none found)")},
        ]
        if folder_problem:
            fields.append({"kind": "note", "value": f"[dim]Deleting the whole folder isn't offered: {folder_problem}."
                                                    "[/dim]"})
        if vols:
            fields.append({"kind": "checkbox", "id": "vols", "value": False,
                           "label": f"Also delete its {len(vols)} named volume(s) — their data is gone for good: "
                                    + ", ".join(vols)[:120]})
        elif vols is None:
            fields.append({"kind": "note", "value": f"⚠️ Couldn't ask {self.eng.name} which named volumes it has — they stay (💾 Volumes "
                                                    "shows them)."})
        fields += [
            {"kind": "note", "value": "💾 A copy of the compose file(s) and .env is kept — ↩ Bring Back a Removed Stack brings "
                                      "the stack back (▶ Up starts it again). [bold]Data isn't copied[/bold]: back it "
                                      "up first if you might need it."},
            {"kind": "button", "id": "bk", "label": "💾 Back Up First…", "status": "",
             "on_press": lambda m: self.backup_stack(s)},
        ]

        def validate(v) -> str | None:
            return None

        def go(v) -> None:
            if not v:
                return
            whole, rm_vols = v["what"] == "folder", bool(v.get("vols"))
            if whole and self._folder_ok_to_delete(s["dir"]):
                return
            if (whole or any(not os.access(f, os.W_OK) for f in files if os.path.exists(f))) and \
                    not self.app._prime_sudo():
                self.app._result("🗑 Delete", False, "Some of these files need sudo to delete — nothing was changed.")
                return
            kept = bm.trash_save("stack", {"name": s["name"], "engine": self.eng.name, "dir": s.get("dir", ""),
                                           "files": ",".join(self._stack_files(s)),
                                           "data_deleted": whole or rm_vols}, files)
            if files and not kept and bm._TRASH_STATE.get("trash_enabled", True):
                self.app._result("🗑 Delete", False, "The copy of its compose file(s) and .env couldn't be made (is the disk "
                                 "full?) — nothing was deleted.")
                return
            # (with a compose file gone, its containers are taken down by name below: no "nothing was done" while it goes on)
            lost = any(x and not os.path.exists(x) for x in s["files"].split(","))
            down = self._compose(s, "down", "--remove-orphans", *(["-v"] if rm_vols else [])) if self.eng.compose and not lost else None
            label = f"label=com.docker.compose.project={s['name']}"
            base = shlex.join(self.eng.base)
            lines = ["set -u", f"echo {shlex.quote('>>> Taking ' + s['name'] + ' down')}"]
            fallback = (f"ids=$({base} ps -aq --filter {shlex.quote(label)}); "
                        f"[ -z \"$ids\" ] || {base} rm -f $ids")
            lines.append(f"{shlex.join(down)} || {{ echo '(compose down failed — removing its containers directly)'; "
                         f"{fallback}; }}" if down else fallback)
            # (still there? Then nothing of it is deleted: the files went, the containers ran on, and it said "deleted")
            lines.append(f"left=$({base} ps -aq --filter {shlex.quote(label)}) && [ -z \"$left\" ] || {{ echo '!!! Its containers "
                         "could not be removed — its files are still there. See the lines above.'; exit 1; }")
            if rm_vols and vols:
                lines.append(f"{base} volume rm {' '.join(shlex.quote(x) for x in vols)} 2>/dev/null; true")
            if whole:
                q = shlex.quote(os.path.realpath(s["dir"]))
                # (looked at again now, after "down": never into something mounted inside it meanwhile)
                lines.append(f"D={q}; while read -r _ m _; do m=$(printf '%b' \"$m\"); case \"$m/\" in \"$D\"/*) "
                             "echo \"!!! $m is mounted inside it - nothing deleted. Unmount it, then delete the stack again.\"; "
                             "exit 1 ;; esac; done < /proc/self/mounts")
                lines.append(f"echo {shlex.quote('>>> Deleting ' + s['dir'])}; rm -rf -- {q} 2>/dev/null || "
                             f"sudo -n rm -rf -- {q}")
            else:
                for f in files:
                    q = shlex.quote(f)
                    lines.append(f"rm -f -- {q} 2>/dev/null || sudo -n rm -f -- {q}")
                if s.get("dir"):
                    lines.append(f"rmdir -- {shlex.quote(s['dir'])} 2>/dev/null; true")
            lines.append(f"echo {shlex.quote('>>> ✅ ' + s['name'] + ' deleted. ' + (kept or ''))}")
            self._known().pop(s["name"], None)
            bm.save_state(self.app.state)
            self._progress(f"🗑 Deleting {s['name']}", ["bash", "-c", "\n".join(lines)])
        def footer(v) -> str | None:
            if v.get("what") == "files" and not v.get("vols"):
                return ("[bold yellow]Your data isn't touched — folders and volumes stay. Only the compose file(s) and "
                        ".env are deleted, and a copy of them is kept: ↩ Bring Back a Removed Stack brings it back."
                        "[/bold yellow]")
            return None      # data is deleted: the standard can't-be-undone warning
        self.app.push_screen(bm.FormModal(f"🗑 Delete stack {s['name']}?", fields, "Delete", "error", validate,
                                          agree_footer=footer), go)

    def _forget(self, s: dict) -> None:
        self._known().pop(s["name"], None)
        bm.save_state(self.app.state)
        self.refresh(True)

    def _stack_update(self, s: dict) -> None:
        pull, up = self._compose(s, "pull"), self._compose(s, "up", "-d")
        if pull and up:
            self._progress(f"⬆ Updating {s['name']}", ["bash", "-c", f"{shlex.join(pull)} && {shlex.join(up)}"])

    def _stack_text(self, s: dict, *args: str) -> None:
        cmd = self._compose(s, *args)
        if not cmd:
            return

        def work() -> None:
            try:
                r = subprocess.run(cmd, capture_output=True, text=True, timeout=120)
                out = (r.stdout or "") + (r.stderr or "")
            except subprocess.TimeoutExpired:
                out = "(timed out)"
            self.app.call_from_thread(self.app._show_text, f"🧩 {s['name']} — {' '.join(args[:1])}", out.strip()[-60000:])
        self.app.run_worker(work, thread=True, group=f"{self.p}-text")

    def _show_compose(self, s: dict) -> None:
        texts = []
        for f in [x for x in s["files"].split(",") if x] or [os.path.join(s["dir"], "docker-compose.yml")]:
            try:
                texts.append(f"# {f}\n" + open(f, encoding="utf-8", errors="replace").read())
            except OSError as e:
                texts.append(f"# {f}\n(can't read it: {e.strerror})")
        self.app._show_text(f"📝 {s['name']}", "\n\n".join(texts))

    # -- images / volumes
    def image_menu(self) -> list:
        i = self._sel("im", self.images)
        if not i:
            return []
        items = []
        if not i["dangling"]:
            items.append(("⬇ Pull the newest version", lambda: self._progress(
                f"⬇ Pulling {i['ref']}", self.eng.base + ["pull", i["ref"]])))
        items.append(("🗑 Remove this image…", lambda: self.app._confirm(
            f"Remove image {i['ref']}?", "Images still used by a container can't be removed (you'll see the error).",
            "Remove", lambda: self._run(f"Remove image {i['ref']}", ["rmi", i["id"] if i["dangling"] else i["ref"]]))))
        return items

    def volume_menu(self) -> list:
        v = self._sel("vo", self.volumes)
        if not v:
            return []
        items = [("🔍 Inspect (where its data lives)", lambda: self._text(f"💾 {v['name']}", ["volume", "inspect", v["name"]])),
                 ("💾 Back up this volume…", lambda: self.backup_volume(v["name"])),
                 ("📥 Restore it from a tarball…", lambda: self.restore_volume(v["name"]))]
        if v["unused"]:
            items.append(("🗑 Delete this volume and its data…", lambda: self.app._confirm(
                f"Delete volume {v['name']}?", "⚠️ Its data is deleted for good. No container uses it right now.",
                "Delete", lambda: self._run(f"Delete volume {v['name']}", ["volume", "rm", v["name"]]))))
        return items

    # -- clean-up with a preview
    def cleanup(self) -> None:
        if not self.ready:
            self.refresh(True)
            return
        stopped = [c for c in self.containers if c["state"] in ("exited", "created", "dead")]
        dangling = [i for i in self.images if i["dangling"]]
        unused_v = [v for v in self.volumes if v["unused"]]

        def work() -> None:
            got = self.eng.networks()
            nets = None if got is None else [n for n in got if n["unused"]]
            self.app.call_from_thread(self._cleanup_form, stopped, dangling, unused_v, nets)
        self.app.run_worker(work, thread=True, group=f"{self.p}-op")

    def _cleanup_form(self, stopped, dangling, unused_v, nets) -> None:
        def lst(xs, key):
            return ("\n".join(f"   • {x[key]}" for x in xs[:12]) + (f"\n   … and {len(xs) - 12} more" if len(xs) > 12 else "")
                    if xs else "   (none)" if xs is not None else "   (couldn't be asked now)")
        fields = [
            {"kind": "note", "value": "Nothing is deleted until you press Clean Up — tick what should go:"},
            {"kind": "checkbox", "id": "c", "value": bool(stopped), "label": f"Stopped containers ({len(stopped)}) — a compose stack's ones come back with ▶ Up"},
            {"kind": "note", "value": lst(stopped, "name")},
            {"kind": "checkbox", "id": "i", "value": bool(dangling), "label": f"Untagged (dangling) images ({len(dangling)})"},
            {"kind": "note", "value": lst(dangling, "id")},
            {"kind": "checkbox", "id": "n", "value": bool(nets), "label": f"Unused networks ({len(nets) if nets is not None else '?'})"},
            {"kind": "note", "value": lst(nets, "name")},
            {"kind": "checkbox", "id": "v", "value": False,
             "label": f"⚠️ Unused volumes — their DATA is deleted ({len(unused_v)}) — off by default"},
            {"kind": "note", "value": lst(unused_v, "name")},
        ]

        def go(v: dict | None) -> None:
            if not v:
                return
            steps = []
            if v.get("c") and stopped:
                steps.append(["rm"] + [c["name"] for c in stopped])
            if v.get("i") and dangling:
                steps.append(["rmi"] + [i["id"] for i in dangling])
            if v.get("n") and nets:
                steps.append(["network", "rm"] + [n["name"] for n in nets])
            if v.get("v") and unused_v:
                steps.append(["volume", "rm"] + [x["name"] for x in unused_v])
            if not steps:
                return

            def work() -> None:
                notes = []
                for st in steps:
                    rc, out = self.eng.run(*st, timeout=600)
                    notes.append(("✅ " if rc == 0 else "⚠️ ") + f"{' '.join(st[:2]) if st[0] in ('network', 'volume') else st[0]}"
                                 + f": {len(st) - (2 if st[0] in ('network', 'volume') else 1)} item(s)"
                                 + ("" if rc == 0 else f" — {out.strip()[-300:]}"))
                self.app.call_from_thread(self.app._result, f"{self.eng.name} clean-up",
                                          all(n.startswith("✅") for n in notes), "\n".join(notes))
                self.app.call_from_thread(self.refresh, True)
            self.app.run_worker(work, thread=True, group=f"{self.p}-op")

        self.app.push_screen(bm.FormModal(f"🧹 {self.eng.name} clean-up", fields, "Clean Up", "warning", agree=True), go)

    # -- newer images
    def check_updates(self) -> None:
        refs = sorted({c["image"] for c in self.containers if c["state"] == "running" and
                       not c["image"].startswith(("sha256:", "<none>")) and "@sha256:" not in c["image"]})
        if not refs:
            self.app._result("Newer images", True, "No running containers with a tagged image.")
            return
        self.app._confirm("⬆ Check for newer images?",
                          f"Pulls the newest version of {len(refs)} image(s) used by running containers "
                          "(downloads, but restarts nothing). Containers whose image got newer are marked ⬆; "
                          "recreate them from their own menu, or ⬆ Update their compose stack.\n\n"
                          + "\n".join(f"• {r}" for r in refs[:20]), "Check", lambda: self._pull_all(refs), "primary")

    def _pull_all(self, refs: list[str]) -> None:
        def work() -> None:
            notes = []
            for n, r in enumerate(refs, 1):
                self.app.call_from_thread(self.app.set_status, f"⬇ [{n}/{len(refs)}] {r}…")
                rc, out = self.eng.run("pull", r, timeout=1800)
                if rc != 0:
                    notes.append(f"⚠️ {r}: {out.strip().splitlines()[-1][-160:] if out.strip() else 'pull failed'}")
            newer, unsure = set(), []
            for c in self.containers:
                if c["state"] != "running" or c["image"] not in refs:
                    continue
                rc1, have = self.eng.run("inspect", "-f", "{{.Image}}", c["name"])
                rc2, want = self.eng.run("image", "inspect", "-f", "{{.Id}}", c["image"])
                if rc1 or rc2:
                    unsure.append(c["name"])
                if rc1 == 0 and rc2 == 0 and have.strip() and want.strip() and have.strip() != want.strip():
                    newer.add(c["name"])
            self.updates = newer
            if unsure:
                notes.append(f"⚠️ Couldn't ask {self.eng.name} which version runs: {', '.join(unsure)}")
            msg = (f"{len(newer)} container(s) can be updated: {', '.join(sorted(newer))}." if newer else
                   "Everything that could be checked is up to date." if notes else "Everything is up to date.") + ("\n\n" + "\n".join(notes) if notes else "")
            self.app.call_from_thread(self.app._result, "Newer images", not notes, msg)
            self.app.call_from_thread(self.refresh, True)
        self.app.run_worker(work, thread=True, group=f"{self.p}-op")

    def live_stats(self) -> None:
        self._terminal(self.eng.base + ["stats"], f">>> {self.eng.name} stats — Ctrl+C to stop.\n")


# ---------------------------------------------------------------------------------------------------------------
_pages: dict[str, Page] = {}


def attach(app, view_id: str, engine_name: str) -> None:
    if view_id in _pages:
        return
    pg = _pages[view_id] = Page(app, view_id, engine_name)
    pg.mount()


def show(app, view_id: str) -> None:
    pg = _pages.get(view_id)
    if pg:
        pg.refresh(force=True)
