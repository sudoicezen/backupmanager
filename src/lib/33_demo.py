# =========================================================================================
# --- 🎬 DEMO MODE: a made-up home server, for trying the program out and for screenshots ---
# =========================================================================================
DEMO_HOST = "homeserver"
_REAL_RUN, _REAL_POPEN = subprocess.run, subprocess.Popen


def _demo_snaps() -> str:
    now = time.time()
    return json.dumps([{"id": f"{i:02x}" * 32, "short_id": f"{i:02x}" * 4, "time": time.strftime(
        "%Y-%m-%dT%H:%M:%S.000000000-06:00", time.localtime(now - (12 - i) * 86400)), "hostname": DEMO_HOST,
        "paths": ["/home/alex/Documents", "/home/alex/Projects"], "tags": ["documents"],
        "summary": {"total_bytes_processed": 41_000_000_000 + i * 90_000_000}} for i in range(1, 12)])


def _demo_ls() -> str:
    rows = [{"struct_type": "snapshot", "id": "0b" * 32}]
    for d in ("/home", "/home/alex", "/home/alex/Documents", "/home/alex/Documents/Taxes",
              "/home/alex/Documents/Letters", "/home/alex/Projects", "/home/alex/Projects/website"):
        rows.append({"struct_type": "node", "type": "dir", "path": d, "name": d.rsplit("/", 1)[-1], "size": 0,
                     "mtime": "2026-12-01T10:00:00-06:00"})
    for f, sz in (("Documents/Taxes/2025-return.pdf", 1_830_000), ("Documents/Taxes/receipts.zip", 48_200_000),
                  ("Documents/Letters/landlord.odt", 31_000), ("Documents/passport-scan.jpg", 2_400_000),
                  ("Projects/website/index.html", 12_000), ("Projects/website/style.css", 4_000),
                  ("Projects/budget.ods", 88_000)):
        rows.append({"struct_type": "node", "type": "file", "path": "/home/alex/" + f, "name": f.rsplit("/", 1)[-1],
                     "size": sz, "mtime": "2026-12-03T18:22:00-06:00"})
    return "\n".join(json.dumps(r) for r in rows)


def demo_answer(cmd) -> tuple[int, str]:
    """What a command would print on the demo server."""
    a = [str(x) for x in cmd] if isinstance(cmd, (list, tuple)) else shlex.split(str(cmd))
    while a and (a[0] in ("sudo", "-n", "env", "sg", "nice", "ionice", "timeout") or "=" in a[0] or
                 re.match(r"^-[a-zA-Z]$", a[0]) or re.match(r"^\d+[sm]?$", a[0])):
        a = a[1:]
    if not a:
        return 0, ""
    p, rest, j = os.path.basename(a[0]), a[1:], " ".join(a[1:])
    if p == "rclone":
        if "listremotes" in rest:
            rem = [("b2-offsite:", "b2"), ("nas-sftp:", "sftp"), ("gdrive:", "drive"), ("photos-crypt:", "crypt")]
            return 0, "\n".join(f"{n:<16}{t}" if "--long" in rest else n for n, t in rem) + "\n"
        if "version" in j:
            return 0, "rclone v1.68.2\n"
        if "about" in rest:
            return 0, json.dumps({"total": 2_000_000_000_000, "used": 812_000_000_000, "free": 1_188_000_000_000})
        if "lsf" in rest:
            items = [("backups/", -1), ("photos/", -1), ("restic-homeserver/", -1), ("README.txt", 1834)]
            if "--dirs-only" in rest:
                return 0, "".join(n + "\n" for n, _s in items if n.endswith("/"))
            if "ps" in rest:
                return 0, "".join(f"{n}\t{sz}\n" for n, sz in items)
            return 0, "".join(n + "\n" for n, _s in items)
        return 0, ""
    if p == "restic":
        if "snapshots" in rest:
            return 0, _demo_snaps()
        if "ls" in rest:
            return 0, _demo_ls()
        if "version" in rest:
            return 0, "restic 0.17.3 compiled with go1.23 on linux/amd64\n"
        if "stats" in rest:
            return 0, json.dumps({"total_size": 43_400_000_000, "total_file_count": 18220})
        return 0, ""
    if p == "virsh":
        vms = {"homeassistant": ("running", "file", "/var/lib/libvirt/images/homeassistant.qcow2"),
               "win11": ("shut off", "file", "/var/lib/libvirt/images/win11.qcow2"),
               "opnsense": ("running", "block", "/dev/zvol/tank/vm/opnsense")}
        if "list" in rest:
            return 0, "\n".join(vms) + "\n"
        name = next((x for x in rest if x in vms), "")
        if "domstate" in rest and name:
            return 0, vms[name][0] + "\n"
        if "domblklist" in rest and name:
            return 0, (" Type   Device   Target   Source\n" + "-" * 60 + "\n" +
                       f" {vms[name][1]}   disk     vda      {vms[name][2]}\n file   cdrom    sda      -\n")
        return 0, ""
    if p == "systemctl":
        if "show" in rest and "ActiveState,UnitFileState" in rest:   # (a job's timer + service, in one call)
            units = rest[rest.index("--") + 1:] if "--" in rest else []
            return 0, "\n\n".join("ActiveState=active\nUnitFileState=enabled" if u.endswith(".timer") else
                                   "ActiveState=inactive\nUnitFileState=static" for u in units) + "\n"
        if "is-active" in rest:
            return 0, "active\n"
        if "is-enabled" in rest:
            return 0, "enabled\n"
        if "list-timers" in rest:
            return 0, ("NEXT LEFT LAST PASSED UNIT ACTIVATES\n"
                       "Mon 2026-12-07 01:30:00 CST 4h Sun 2026-12-06 01:30:00 CST 19h restic-backup-documents.timer"
                       " restic-backup-documents.service\n")
        return 0, ""
    if p == "zpool":
        if "status" in rest:
            return 0, "  pool: tank\n state: ONLINE\n  scan: scrub repaired 0B in 03:12:44 with 0 errors\nconfig:\n"
        if "name,size,alloc,free,health" in j:
            return 0, "tank\t7.25T\t3.12T\t4.13T\tONLINE\nbackup\t3.62T\t1.40T\t2.22T\tONLINE\n"
        return 0, "tank\nbackup\n"
    if p == "zfs":
        if "snapshot" in j:
            now = int(time.time())
            when = (lambda t: str(t)) if "-p" in rest else (lambda t: time.strftime("%a %b %d %H:%M %Y", time.localtime(t)))
            return 0, "".join(f"tank/data@auto-{time.strftime('%Y-%m-%d_%H00', time.localtime(now - h * 3600))}\t"
                              f"{h * 3}M\t412G\t{when(now - h * 3600)}\n" for h in range(1, 13))
        if "name,mountpoint" in rest:
            return 0, "tank\t/tank\ntank/data\t/tank/data\n"
        if "avail" in j:
            return 0, "tank\t4540000000000\nbackup\t2440000000000\n"
        return 0, "tank\t3.12T\t4.13T\t/tank\ntank/data\t2.90T\t4.13T\t/tank/data\n"
    if p in ("docker", "podman"):
        names = ["immich_server", "immich_postgres", "immich_redis", "nextcloud", "nextcloud-db", "jellyfin",
                 "homeassistant", "uptime-kuma"]
        if "compose" in rest and "ls" in rest:
            return 0, json.dumps([{"Name": "immich", "Status": "running(3)", "ConfigFiles": "/srv/stacks/immich/docker-compose.yml"},
                                  {"Name": "nextcloud", "Status": "running(2)", "ConfigFiles": "/srv/stacks/nextcloud/compose.yml"}])
        stacks = {"immich_server": "immich", "immich_postgres": "immich", "immich_redis": "immich", "nextcloud": "nextcloud",
                  "nextcloud-db": "nextcloud"}
        imgs = {"immich_server": "ghcr.io/immich-app/immich-server:v1.122.0", "immich_postgres": "tensorchord/pgvecto-rs:pg14",
                "immich_redis": "redis:7", "nextcloud": "nextcloud:30", "nextcloud-db": "mariadb:11",
                "jellyfin": "jellyfin/jellyfin:10.10", "homeassistant": "ghcr.io/home-assistant/home-assistant:stable",
                "uptime-kuma": "louislam/uptime-kuma:1"}
        ports = {"immich_server": "0.0.0.0:2283->2283/tcp", "nextcloud": "0.0.0.0:8080->80/tcp",
                 "jellyfin": "", "homeassistant": "", "uptime-kuma": "0.0.0.0:3001->3001/tcp"}
        if "{{json .}}" in rest or "json" in rest:
            if "ps" in rest:
                return 0, "\n".join(json.dumps({"ID": f"{i:064x}", "Names": n, "Image": imgs[n], "Ports": ports.get(n, ""),
                                                "State": "exited" if n == "jellyfin" else "running",
                                                "Status": "Exited (137) 14 minutes ago" if n == "jellyfin" else "Up 3 days",
                                                "Labels": (f"com.docker.compose.project={stacks[n]}," +
                                                           f"com.docker.compose.project.working_dir=/srv/stacks/{stacks[n]}")
                                                if n in stacks else "", "Networks": stacks.get(n, "bridge")})
                                     for i, n in enumerate(names)) + "\n"
            if "stats" in rest:
                return 0, "\n".join(json.dumps({"Name": n, "CPUPerc": f"{(i * 7) % 23 / 10:.2f}%",
                                                "MemUsage": f"{80 + i * 61}MiB / 31.2GiB"}) for i, n in enumerate(names)
                                     if n != "jellyfin") + "\n"
            if "images" in rest:
                return 0, "\n".join(json.dumps({"Repository": v.rsplit(":", 1)[0], "Tag": v.rsplit(":", 1)[1],
                                                "ID": f"{i:012x}", "Size": f"{180 + i * 97}MB", "CreatedSince": f"{i + 1} weeks ago"})
                                     for i, v in enumerate(sorted(set(imgs.values())))) + "\n"
            if "volume" in rest:
                return 0, "\n".join(json.dumps({"Name": v, "Driver": "local"}) for v in
                                     ("immich_model-cache", "nextcloud_html", "homeassistant_config")) + "\n"
            if "network" in rest:
                return 0, "\n".join(json.dumps({"Name": v, "Driver": "bridge"}) for v in
                                     ("bridge", "immich_default", "nextcloud_default")) + "\n"
        if "ps" in rest:
            if "{{.Names}}\t{{.Image}}\t{{.State}}" in j:
                return 0, "".join(f"{n}\tdemo/{n}:latest\t{'exited' if n == 'jellyfin' else 'running'}\n" for n in names)
            if "{{.ID}}" in j:
                return 0, "".join(f"{i:012x}\t{n}\tdemo/{n}:latest\tUp 3 days\n" for i, n in enumerate(names))
            return 0, "\n".join(names) + "\n"
        if "inspect" in rest:
            return 0, ("exited  \n" if "jellyfin" in j else "running healthy\n")
        if "version" in j:
            return 0, "Docker version 27.3.1, build ce12230\n"
        return 0, ""
    if p == "virsh":
        if "list" in rest:
            return 0, "win11\nubuntu-test\n"
        if "domstate" in rest:
            return 0, "running\n"
        return 0, ""
    if p == "ss":
        return 0, ("LISTEN 0 4096 0.0.0.0:22 0.0.0.0:* users:((\"sshd\",pid=1,fd=3))\n"
                   "LISTEN 0 4096 0.0.0.0:2283 0.0.0.0:* users:((\"docker-proxy\",pid=2,fd=4))\n")
    if p == "loginctl":
        return 0, "Linger=yes\n"
    if p in ("id", "groups"):
        return 0, "alex sudo docker libvirt\n"
    if p == "hostname":
        return 0, f"{DEMO_HOST}\n" if not rest else "192.168.1.20\n"
    if p == "ping":
        return 0, "rtt min/avg/max/mdev = 0.4/0.6/0.9/0.1 ms\n"
    if p == "lsblk":
        if "-b" in rest:     # sizes in bytes, as numbers (the Disks page asks for those)
            tb = 1000 ** 4
            sz = {"1.8T": int(1.8 * tb), "8T": 8 * tb, "4T": 4 * tb}
        else:
            sz = {}
        return 0, json.dumps({"blockdevices": [
            {"name": "nvme0n1", "size": sz.get("1.8T", "1.8T"), "type": "disk", "model": "Samsung 990 Pro", "mountpoints": [None],
             "children": [{"name": "nvme0n1p2", "size": sz.get("1.8T", "1.8T"), "type": "part", "mountpoints": ["/"], "fstype": "ext4"}]},
            {"name": "sda", "size": sz.get("8T", "8T"), "type": "disk", "model": "WDC WD80EFZZ", "mountpoints": [None], "fstype": "zfs_member"},
            {"name": "sdb", "size": sz.get("8T", "8T"), "type": "disk", "model": "WDC WD80EFZZ", "mountpoints": [None], "fstype": "zfs_member"},
            {"name": "sdc", "size": sz.get("4T", "4T"), "type": "disk", "model": "Seagate Expansion", "tran": "usb",
             "mountpoints": ["/mnt/usb-backup"], "fstype": "ext4"}]})
    return 0, ""


def _demo_safe(cmd, **kw):
    if isinstance(cmd, list) and len(cmd) > 3 and cmd[3] == "bm-demo":   # already answered (run → Popen)
        return cmd
    rc, out = demo_answer(cmd)
    return ["sh", "-c", 'printf "%s" "$1"; exit "$2"', "bm-demo", out, str(rc)]


def install_demo_fakes() -> None:
    """Every outside command gets a canned answer (a harmless printf) — nothing on this computer is touched."""
    import asyncio as _aio
    import getpass as _gp

    def run(cmd, *a, **kw):
        kw.pop("shell", None)
        kw.pop("executable", None)
        kw.pop("cwd", None)
        return _REAL_RUN(_demo_safe(cmd), *a, **kw)

    class Popen(_REAL_POPEN):
        def __init__(self, cmd, *a, **kw):
            kw.pop("shell", None)
            kw.pop("executable", None)
            kw.pop("cwd", None)
            super().__init__(_demo_safe(cmd), *a, **kw)

    subprocess.run = run
    subprocess.Popen = Popen
    subprocess.check_output = lambda cmd, *a, **kw: run(cmd, *a, capture_output=True, **{
        k: v for k, v in kw.items() if k not in ("stdout", "stderr")}).stdout
    subprocess.call = lambda cmd, *a, **kw: run(cmd, *a, **kw).returncode
    real_exec = _aio.create_subprocess_exec

    async def cexec(*cmd, **kw):
        return await real_exec(*_demo_safe(list(cmd)), **{k: v for k, v in kw.items() if k != "cwd"})

    async def cshell(cmd, **kw):
        return await real_exec(*_demo_safe(cmd), **{k: v for k, v in kw.items() if k != "cwd"})
    _aio.create_subprocess_exec = cexec
    _aio.create_subprocess_shell = cshell
    known = {"rclone", "restic", "borg", "kopia", "zfs", "zpool", "docker", "virsh", "virt-install", "qemu-img",
             "systemctl", "journalctl", "sudo", "ssh", "scp", "rsync", "curl", "flock", "inotifywait", "smartctl",
             "btrfs", "lsblk", "ss", "fusermount3", "apprise", "syncthing", "wg", "ufw", "git", "bash", "sh",
             "python3", "tar", "zstd", "gpg", "mount", "loginctl", "sqlite3"}
    real_which = shutil.which
    shutil.which = lambda name, *a, **kw: f"/usr/bin/{name}" if name in known else real_which(name, *a, **kw)
    socket.gethostname = lambda: DEMO_HOST
    _gp.getuser = lambda: "alex"
    real_ismount = os.path.ismount
    os.path.ismount = lambda p: str(p).startswith("/home/alex/mounts/") or real_ismount(p)
    # nothing about the real computer shows: its mounts, its home folders
    g = globals()
    g["_proc_mounts"] = lambda: [("/dev/nvme0n1p2", "/", "ext4"), ("tank", "/tank", "zfs"), ("tank/data", "/tank/data", "zfs"),
                                 ("/dev/sdc1", "/mnt/usb-backup", "ext4"), ("nas-sftp:", "/home/alex/mounts/nas", "fuse.rclone"),
                                 ("gdrive:", "/home/alex/mounts/gdrive", "fuse.rclone")]
    g["find_unprotected"] = lambda state, protected, repo_dirs: [
        {"path": "/etc", "why": "system settings (/etc)", "partly": [], "holds_backups": False},
        {"path": "/var/lib/docker/volumes", "why": "Docker volumes", "partly": [], "holds_backups": False},
        {"path": "/home/alex/Pictures", "why": "a pictures folder", "partly": [], "holds_backups": False}]
    # (two programs with a newer version, so the Programs page shows what it's for)
    real_report = g["tool_update_report"]

    def report(*a, **kw):
        rep = real_report(*a, **kw)
        for r in rep["rows"]:
            if new := {"rclone": "1.71.0", "restic": "0.18.1"}.get(r["id"]):
                r.update(repo=new, update="pkg", blocked=False, severity=1, notes=[])
        return rep
    g["tool_update_report"] = report


def demo_seed() -> None:
    """The made-up home server's settings, logs and reports."""
    if STATE_FILE.exists():
        return
    home = "/home/alex"     # what the made-up server shows (the demo's own files live in a throw-away folder)
    for d in (CONFIG_DIR, RESTIC_LOGS_DIR, backup_logs_dir("borg"), SYSTEMD_USER_DIR, RESTIC_SECRETS_DIR, BR_LOG_DIR):
        Path(d).mkdir(parents=True, exist_ok=True)
    now = time.time()

    def log(path: Path, when: float, body: str) -> None:
        path.write_text(body)
        os.utime(path, (when, when))
    for name in ("documents", "photos", "vms"):
        for day in range(0, 9):
            t = now - day * 86400 - 3600 * 5
            log(RESTIC_LOGS_DIR / f"{name}-{time.strftime('%Y-%m-%d_%H-%M-%S', time.localtime(t))}.log", t,
                f"=== {time.ctime(t)} ===\nFiles:          {12 + day} new,    {40 + day} changed, 18160 unmodified\n"
                f"Added to the repository: {120 + day * 7}.4 MiB (88.1 MiB stored)\nsnapshot {day:02x}a1b2c3 saved\n"
                f"Completed restic backup ({name})\n=== done ===\n")
        (RESTIC_SECRETS_DIR / f"{name}.pass").write_text("demo-password-not-real\n")
        os.chmod(RESTIC_SECRETS_DIR / f"{name}.pass", 0o600)
    (RESTIC_SECRETS_DIR / "borg.pass").write_text("demo-password-not-real\n")
    os.chmod(RESTIC_SECRETS_DIR / "borg.pass", 0o600)
    src_mod = Path(__file__).resolve().parent / "modules"      # the optional Docker / Podman pages
    if src_mod.is_dir():
        MODULES_DIR.mkdir(parents=True, exist_ok=True)
        for f in src_mod.glob("*.py"):
            shutil.copy2(f, MODULES_DIR / f.name)
    for day in range(0, 5):
        t = now - day * 86400 - 3600 * 3
        log(backup_logs_dir("borg") / f"home-to-nas-{time.strftime('%Y-%m-%d_%H-%M-%S', time.localtime(t))}.log", t,
            "Creating archive\nThis archive:  52.10 GB  41.02 GB  210.11 MB\n=== done ===\n")
    t = now - 4 * 3600
    log(BR_LOG_DIR / f"backupmanager-backrest-server-apps-{time.strftime('%Y-%m-%d_%H-%M-%S', time.localtime(t))}.log",
        t, "--- destination 1/2: server-apps → rclone:b2-offsite:apps\nsnapshot 9f2e11aa saved\n"
           "--- destination 2/2: apps-to-nas → sftp:backup@nas.local:/backups/apps\nsnapshot 4c7d0e19 saved\n=== done ===\n")
    jobs = [{"name": "documents", "source": f"{home}/Documents", "sources": [f"{home}/Documents", f"{home}/Projects"],
             "repo": "/mnt/usb-backup/restic", "password_file": str(RESTIC_SECRETS_DIR / "documents.pass"),
             "schedule": "*-*-* 01:30:00", "timer_enabled": True,
             "extra_repos": [{"repo": "rclone:b2-offsite:alex-docs", "password_file":
                              str(RESTIC_SECRETS_DIR / "documents.pass")}],
             "check": {"enabled": True}, "drill": {"enabled": True}},
            {"name": "photos", "source": "/srv/photos", "sources": ["/srv/photos"], "repo": "rclone:b2-offsite:alex-photos",
             "password_file": str(RESTIC_SECRETS_DIR / "photos.pass"), "schedule": "*-*-* 02:00:00",
             "timer_enabled": True},
            {"name": "vms", "source": "/var/lib/libvirt/images", "sources": ["/var/lib/libvirt/images",
                                                                            f"{home}/vm-definitions"],
             "repo": "sftp:backup@nas.local:/backups/vms", "password_file": str(RESTIC_SECRETS_DIR / "vms.pass"),
             "schedule": "Sun *-*-* 03:00:00", "timer_enabled": True,
             "pre_steps": [{"type": "vm", "vm": "homeassistant", "mode": "snapshot", "uri": "qemu:///system",
                            "folder": f"{home}/vm-definitions",
                            "label": "VM homeassistant: live snapshot during the backup"}]}]
    st = {**DEFAULT_STATE, "settings_format": SETTINGS_FORMAT, "restic_jobs": jobs, "first_run_done": True,
          "welcome_done": True,
          "backup_jobs": [{"name": "home-to-nas", "engine": "borg", "source": home, "sources": [home],
                           "repo": "ssh://backup@nas.local/./borg/home", "password_file": str(RESTIC_SECRETS_DIR / "borg.pass"),
                           "schedule": "*-*-* 03:00:00", "timer_enabled": True}],
          "backrest_jobs": [{"name": "server-apps", "plan_id": "server-apps", "uri": "rclone:b2-offsite:apps",
                             "host": DEMO_HOST, "tags": ["plan:server-apps"], "paths": ["/immich", "/nextcloud"],
                             "maps": [{"snap": "/immich", "host": "/srv/stacks/immich"},
                                      {"snap": "/nextcloud", "host": "/srv/stacks/nextcloud"}],
                             "schedule": "*-*-* 02:30:00", "timer_enabled": True, "real_paths": True,
                             "merged_plans": [{"name": "apps-to-nas", "plan_id": "apps-to-nas", "host": DEMO_HOST,
                                               "uri": "sftp:backup@nas.local:/backups/apps", "tags": ["plan:apps-to-nas"],
                                               "paths": ["/immich", "/nextcloud"], "real_paths": True}],
                             "pre_steps": [{"type": "postgres", "container": "immich_postgres", "folder":
                                            "/srv/stacks/immich/dumps", "label": "dump immich_postgres"}]}],
          "syncs": [{"id": "music", "label": "music-to-nas", "source": "/srv/media/music", "dest": "nas-sftp:music",
                     "mode": "oneway", "schedule": "hourly", "enabled": True},
                    {"id": "notes", "label": "notes-two-way", "source": f"{home}/Notes", "dest": "gdrive:Notes",
                     "mode": "bisync", "realtime": True, "enabled": True}],
          "mounts": [{"name": "nas", "remote": "nas-sftp:", "mount_point": f"{home}/mounts/nas", "enabled": True},
                     {"name": "gdrive", "remote": "gdrive:", "mount_point": f"{home}/mounts/gdrive", "enabled": True}],
          "snapshot_jobs": [{"name": "tank-data-hourly", "fs": "zfs", "kind": "zfs", "target": "tank/data",
                             "dataset": "tank/data", "schedule": "hourly", "keep": 48, "max_days": 14}],
          "plugins_enabled": sorted(PLUGINS),
          "modules_enabled": ["docker", "podman"],
          "monitors": [{"id": f"m{i}", "type": t, "name": n, "target": x, "enabled": True, "grace_min": 3,
                        "repeat_h": 6, "every_min": 1}
                       for i, (t, n, x) in enumerate([("container", "immich_server", "immich_server"),
                                                      ("container", "nextcloud", "nextcloud"),
                                                      ("container", "jellyfin", "jellyfin"),
                                                      ("vm", "win11", "win11"),
                                                      ("http", "cloud.example.com", "https://cloud.example.com"),
                                                      ("ping", "router", "192.168.1.1")])],
          "repo_sizes": {"restic:documents": {"bytes": 43_400_000_000, "time": now, "history": []},
                         "restic:photos": {"bytes": 612_000_000_000, "time": now, "history": []},
                         "backrest:server-apps": {"bytes": 88_000_000_000, "time": now, "history": []},
                         "borg:home-to-nas": {"bytes": 41_000_000_000, "time": now, "history": []}},
          "notify": {**NOTIFY_DEFAULTS, "ntfy_url": "https://ntfy.sh/alex-demo-alerts"},
          "status_web": {"enabled": True, "bind": "127.0.0.1", "port": 8787}}
    ws = {}
    for i, m in enumerate(st["monitors"]):
        down = m["name"] == "jellyfin"
        hist = ("1" * 1300 + "0" * 14) if down else ("1" * 1430 + "0" * 3 + "1" * 7)
        ws[m["id"]] = {"status": "down" if down else "up", "hist": hist, "last_check": now - 20,
                       "detail": "exited (137)" if down else ("HTTP 200" if m["type"] == "http" else "running"),
                       "ms": 84.0 if m["type"] == "http" else (0.6 if m["type"] == "ping" else None),
                       **({"down_since": now - 840, "alerted": True} if down else {"up_since": now - 3 * 86400})}
    WATCH_STATE.parent.mkdir(parents=True, exist_ok=True)
    WATCH_STATE.write_text(json.dumps(ws))
    rd = HOME / "backupmanager-rehearsal" / "home-server"
    rd.mkdir(parents=True, exist_ok=True)
    plan = {"name": "home-server", "stage": "/var/tmp/bmdr-home-server", "mode": "light",
            "store_kind": "dir", "store": "/var/lib/libvirt/images/bmdr",
            "sources": [{"kind": "backrest", "job": "server-apps", "label": "server-apps (Backrest)",
                         "time": time.strftime("%Y-%m-%dT%H:%M", time.localtime(now - 86400))}],
            "items": [{"path": "/srv/stacks", "target": "/srv/stacks", "size": 2_100_000_000, "action": "restore", "src": 0},
                      {"path": "/srv/photos", "target": "/srv/photos", "size": 598_000_000_000, "action": "share", "src": 0}],
            "syncs": [{"name": "music-to-nas", "source": "/srv/media/music", "dest": "nas-sftp:music", "share": True}],
            "stacks": []}
    (rd / "plan.json").write_text(json.dumps(plan))
    (rd / "timings.txt").write_text("0 build the VM\n412 restore from your backups\n655 copy the restored files\n"
                                    "742 container images\n931 cut the VM off\n1004 start everything\n1388 done\n")
    (rd / "images.txt").write_text("host ghcr.io/immich-app/immich-server:v1.122.0\nhost tensorchord/pgvecto-rs:pg14\n"
                                   "host nextcloud:30\nhost mariadb:11\n")
    (rd / "report.json").write_text(json.dumps({
        "isolation": {"ok": True, "leaks": []}, "disabled": [
            "4 backup job(s), sync(s) and schedule(s) in the restored backupmanager settings — all switched off"],
        "shares": [{"target": "/srv/photos", "kind": "backup", "source": "server-apps (Backrest)", "ok": True},
                   {"target": "/srv/media/music", "kind": "sync", "source": "music-to-nas", "ok": True}],
        "stacks": [{"name": "immich", "ok": True, "secs": 312, "containers": [
            {"name": f"immich_{x}", "service": x, "state": "running", "health": "healthy"} for x in ("server", "postgres", "redis")],
            "dbs": [{"service": "database", "dump": "/srv/photos/backups/immich-db-backup-20261205.sql.gz", "loaded": True,
                     "detail": "no errors"}],
            "ports": [{"service": "immich-server", "port": 2283, "http": 200}],
            "immich": {"ping": True, "assets": 48213, "missing": 0, "missing_examples": [],
                       "oauth": "OAuth was on — switched off for the rehearsal, password login on",
                       "admin_password": "Rehearsal-7Kq2"}, "notes": []},
                   {"name": "nextcloud", "ok": True, "secs": 141, "containers": [
                       {"name": "nextcloud", "service": "app", "state": "running", "health": ""},
                       {"name": "nextcloud-db", "service": "db", "state": "running", "health": "healthy"}],
                    "dbs": [{"service": "db", "tables": {"nextcloud": 187}, "check": True}],
                    "ports": [{"service": "app", "port": 8080, "http": 200}], "notes": []}]}))
    for u in ("restic-backup-documents", "restic-backup-photos", "borg-backup-home-to-nas", "rclone-mount-nas",
              "rclone-mount-gdrive", "backupmanager-watch", "backupmanager-health"):
        (SYSTEMD_USER_DIR / f"{u}.service").write_text("[Service]\nExecStart=/bin/true\n")
        if not u.startswith("rclone-mount"):
            (SYSTEMD_USER_DIR / f"{u}.timer").write_text("[Timer]\nOnCalendar=daily\n")
    for sj in st["syncs"]:
        with contextlib.suppress(Exception):
            un = sync_unit_name(sj)
            (SYSTEMD_USER_DIR / f"{un}.service").write_text("[Service]\nExecStart=/bin/true\n")
            (SYSTEMD_USER_DIR / f"{un}.timer").write_text("[Timer]\nOnCalendar=hourly\n")
    st["rehearsals"] = [{"name": "home-server", "dir": str(rd), "from": ["server-apps (Backrest)"], "created": now - 86400,
                         "last_run": now - 80000, "last_ok": True, "monthly": True}]
    save_state(st)


SCREENSHOTS = [
    ("home", "view-home", None), ("menu", "view-home", "menu"), ("all-my-backups", "view-backups", None),
    ("all-my-backups-job-menu", "view-backups", "enter:hub-table"), ("recovery-scorecard", "view-recovery", None),
    ("recovery-rehearsal-report", "view-rehearsal", "drreport"), ("security-check", "view-seccheck", None),
    ("uptime-monitor", "view-uptime", None), ("restic", "view-restic", None),
    ("snapshot-browser", "view-restic", "snapshots"), ("rclone-remotes", "view-remotes", None),
    ("sync-jobs", "view-syncs", None), ("zfs-snapshots", "view-zfs-snap", None),
    ("docker", "view-docker", None),
    ("setup-doctor", "view-doctor", None), ("notifications", "view-notify", None),
    ("home-windows95", "view-home", "win95"), ("virtual-machines", "view-vms", None),
    ("changed-files", "view-files", None), ("programs", "view-syscheck", None),
]


async def _take_screenshots(folder: Path, size: tuple[int, int] = (172, 50)) -> int:
    folder.mkdir(parents=True, exist_ok=True)
    app = BackupManagerApp()
    n = 0
    done: list[tuple[str, str]] = []
    async with app.run_test(size=size) as pilot:
        await pilot.pause(3)

        async def clear() -> None:
            for _ in range(10):
                if len(app.screen_stack) <= 1:
                    break
                app.pop_screen()
                await pilot.pause(0.15)
            with contextlib.suppress(Exception):
                app.clear_notifications()
        for i, (name, view, act) in enumerate(SCREENSHOTS, 1):
            await clear()
            try:
                app._switch_to_view(view)
                await pilot.pause(2.5)
                if act == "menu":
                    app.action_open_menu()
                elif act and act.startswith("enter:"):
                    app.query_one("#" + act[6:]).focus()
                    await pilot.pause(0.3)
                    await pilot.press("enter")
                elif act == "drreport":
                    if "vmlab" in NS_LOADED:
                        app._dr_report((app.state.get("rehearsals") or [None])[0])
                elif act == "snapshots":
                    app._open_snapshot_browser(app._restic_ctx_for_job(app.state["restic_jobs"][0], 1))
                elif act == "win95":
                    app.bm_apply_theme("win95")
                await pilot.pause(2.5)
                with contextlib.suppress(Exception):
                    app.clear_notifications()
                await pilot.pause(0.3)
                app.save_screenshot(filename=f"{i:02d}-{name}.svg", path=str(folder))
                svg_give_size(folder / f"{i:02d}-{name}.svg")
                done.append((f"{i:02d}-{name}.svg", name))
                n += 1
                print(f"  {i:02d}-{name}.svg", flush=True)
            except Exception as e:  # noqa: BLE001
                print(f"  {name}: skipped ({e})", flush=True)
        (folder / "status-page.html").write_text(status_html(status_data(app.state)))
    # a gallery page: GitHub shows a folder's README.md under its file list — every screen, large, one per row
    (folder / "README.md").write_text(
        "# backupmanager screenshots\n\nMade by the demo mode (`./backupmanager.py --screenshots`): a made-up home "
        "server, refreshed on every push. Click a picture for full size.\n\n"
        + "".join(f"## {name.replace('-', ' ').capitalize()}\n\n[![{name}]({f})]({f})\n\n" for f, name in done))
    return n


def svg_give_size(path: Path) -> None:
    """Rich writes the terminal picture with a viewBox only: shown as an image (GitHub, a browser) it then has no size
    and falls back to a tiny 300×150 box (or none, in a table). Its own width and height make it show full size."""
    try:
        t = path.read_text()
    except OSError:
        return
    tag = re.search(r"<svg\b[^>]*>", t)          # (the opening tag, wherever it starts: an <?xml?> line before it)
    if not tag or re.search(r'\s(width|height)="', tag.group(0)):
        return
    m = re.search(r'\sviewBox="0 0 ([0-9.]+) ([0-9.]+)"', tag.group(0))
    if not m:
        return
    w, h = round(float(m.group(1))), round(float(m.group(2)))
    at = tag.start() + m.start()
    path.write_text(t[:at] + f' width="{w}" height="{h}"' + t[at:])


def send_overdue(state: dict, title: str, text: str, source: str = "Overdue check") -> bool:
    """The daily "this didn't run" alert: the last thing that would tell you, so it waits for the network (this check
    also runs right after waking from sleep) instead of being tried once. True = somebody got it (or nothing is set up)."""
    only, got = None, 0
    for wait in (30, 60, 120, None):
        rep: dict = {}
        errs = send_notifications(state, title, text, source=source, only=only, report=rep) or []
        got += rep.get("sent") or 0
        only = alert_unsent(errs, lasting=True)
        if not only or wait is None:
            return bool(got) or not errs
        time.sleep(float(os.environ.get("BM_RETRY_WAIT") or wait))


SPACE_SAID = CONFIG_DIR / "space-said.json"


def space_to_say(state: dict, kind: str, now_levels: dict[str, int]) -> set[str]:
    """Which places to warn about now: {place: level, lower = worse}. A disk that's nearly full was said every day, for ever:
    now when it gets worse, and once a week (or every day: Notifications › Advanced). Remembered by space_said()."""
    if notify_cfg(state).get("space_repeat") == "daily":
        return set(now_levels)
    try:
        was = json.loads(SPACE_SAID.read_text()).get(kind) or {}
    except (OSError, ValueError, AttributeError):
        was = {}
    out = set()
    for place, lvl in now_levels.items():
        w = was.get(place) if isinstance(was, dict) else None
        if not (isinstance(w, list) and len(w) == 2 and all(isinstance(x, (int, float)) for x in w)) or lvl < w[0] or \
                not 0 <= time.time() - w[1] < 6.9 * 86400:
            out.add(place)
    return out


def space_said(kind: str, now_levels: dict[str, int], told: set[str]) -> None:
    try:
        d = json.loads(SPACE_SAID.read_text())
        d = d if isinstance(d, dict) else {}
    except (OSError, ValueError):
        d = {}
    was = d.get(kind) if isinstance(d.get(kind), dict) else {}
    # (a place that's fine again is forgotten: the next time counts as new)
    d[kind] = {p: [lvl, time.time()] if p in told else was.get(p, [lvl, 0]) for p, lvl in now_levels.items()}
    with contextlib.suppress(OSError):
        SPACE_SAID.write_text(json.dumps(d))


REPORTS_SENT = CONFIG_DIR / "reports-sent.json"


def _report_day(kind: str, cfg: dict, now: float | None = None) -> str:
    """The last day this report was due, as YYYY-MM-DD."""
    t = time.localtime(now)
    if kind == "monthly":
        return time.strftime("%Y-%m-01", t)
    names = ["Mon", "Tue", "Wed", "Thu", "Fri", "Sat", "Sun"]
    want = names.index(cfg.get("digest_day")) if cfg.get("digest_day") in names else 0
    day = datetime(t.tm_year, t.tm_mon, t.tm_mday) - timedelta(days=(t.tm_wday - want) % 7)
    return day.strftime("%Y-%m-%d")


def _reports_sent() -> dict:
    try:
        d = json.loads(REPORTS_SENT.read_text())
    except (OSError, ValueError):
        d = None
    return d if isinstance(d, dict) else {}


def report_due(kind: str, cfg: dict) -> bool:
    due, last = _report_day(kind, cfg), str(_reports_sent().get(kind) or "")
    today = time.strftime("%Y-%m-%d")
    last = "" if last > today else last      # (noted while the clock was ahead)
    if not last:       # (never noted yet: not one out of the blue right after an update — but counted from today, or a computer that's
        with contextlib.suppress(OSError):      # always off on that day never got one)
            REPORTS_SENT.write_text(json.dumps({**_reports_sent(), kind: "0000-00-00" if today == due else today}))
        return today == due
    return last < due


def report_sent(kind: str, rep: dict) -> None:
    if not rep.get("sent"):
        return         # (nobody got it: tomorrow's check tries again)
    d = {**_reports_sent(), kind: time.strftime("%Y-%m-%d")}
    with contextlib.suppress(OSError):
        REPORTS_SENT.write_text(json.dumps(d))


def run_health_alerts() -> int:
    state = load_state()
    write_prom_metrics(state)
    cfg = notify_cfg(state)
    rows = backup_health(state)
    host = socket.gethostname()
    if cfg.get("stale_alerts"):
        lines = [f"{r['name']} ({r['kind']}): last success {fmt_age(r['age'])}, schedule {r['schedule']}" + (
            f" — still running, started {fmt_age((time.time() - r['running']) / 86400)}" if r.get("running") else "") + (f" — {r['broken']}: 🩺 Setup Doctor writes it again" if r.get("broken") else "")
            for r in rows if r["stale"] and (cfg.get("off_overdue", True) or (r.get("job") or {}).get("alert") != "off")]
        try:
            lines += sync_overdue(state)
        except Exception as e:  # noqa: BLE001
            print(f"sync check: {e}", file=sys.stderr)
        if lines:
            send_overdue(state, f"⚠️ Overdue on {host}", "\n".join(lines))
    if cfg.get("stale_alerts"):
        # (cloud destinations too, where the provider reports its free space) — each check on its own: a surprise
        # in one never stops the others, the digest or the monthly report
        try:
            soon = [r for r in disk_forecast(state, remote=True, growing_only=True)
                    if r["days"] is not None and r["days"] < 21]
            lv = {str(r.get("dest") or r.get("path") or r.get("name") or r): sum(r["days"] >= x for x in (3, 7, 14)) for r in soon}
            say = space_to_say(state, "soon", lv)
            if say:
                rep: dict = {}
                err = send_notifications(state, f"💾 A backup destination fills up soon on {host}", forecast_text(soon),
                                         source="Space forecast", report=rep)
                if rep.get("sent") or not err:
                    space_said("soon", lv, set(lv))
            else:
                space_said("soon", lv, set())
        except Exception as e:  # noqa: BLE001
            print(f"space forecast: {e}", file=sys.stderr)
        try:
            low = sync_dests_low_on_space(state)
            lv = {d: sum(f / max(t, 1) >= x for x in (0.01, 0.02, 0.05)) for d, f, t in low}
            say = space_to_say(state, "low", lv)
            if not say:
                space_said("low", lv, set())
            rep = {}
            if say:
                err = send_notifications(state, f"💾 A place your syncs use is almost full on {host}",
                                   "\n".join(f"⚠️ {d}: {human_size(f)} free of {human_size(t)} — syncs there will fail "
                                             "once it's full. Free some space, or skip / move big folders."
                                             for d, f, t in low), source="Space check", report=rep)
                if rep.get("sent") or not err:
                    space_said("low", lv, set(lv))
        except Exception as e:  # noqa: BLE001
            print(f"sync space check: {e}", file=sys.stderr)
    anomaly_alerts(state)
    with contextlib.suppress(Exception):
        sync_reminders(state, lambda wait: send_overdue(
            state, f"✋ A sync still waits for your answer on {host}", "Nothing is copied until you decide (Enter on it, in the app):\n" +
            "\n".join(f"⚠️ {x}" for x in wait), source="Sync reminder"))
    try:
        down = [x for x in left_stopped() if x["asked"]]
        if down:
            send_overdue(state, f"⚠️ Still stopped since a backup on {host}", "\n".join(
                f"⚠️ {x['name']} ({x['job']}): start it with  {x['cmd']}" for x in down), source="Container check")
    except Exception as e:  # noqa: BLE001
        print(f"container check: {e}", file=sys.stderr)
    # (the day it's due, or the first day after it that this computer is on: switched off on Mondays, it never came)
    if cfg.get("digest") and report_due("digest", cfg):
        text, nbad = everything_report(state)
        send_notifications(state, f"📰 Weekly backup summary — {host}" + (f" ({nbad} need attention)" if nbad else ""),
                           text, ok=not nbad, source="Weekly summary", report=(rw := {}))
        report_sent("digest", rw)
    if cfg.get("monthly") and report_due("monthly", cfg):
        text, nbad = monthly_report(state)
        send_notifications(state, f"🗓 Monthly backup report — {host}, {time.strftime('%B %Y')}" +
                           (f" ({nbad} need attention)" if nbad else ""), text, ok=not nbad, source="Monthly report", report=(rm := {}))
        report_sent("monthly", rm)
    # 📏 last: the alerts above never wait for it (it can take a while), and it writes only its own file —
    # never the settings you may be changing in the app meanwhile
    try:
        if refresh_sizes(state):
            save_measured(state)
    except Exception as e:  # noqa: BLE001
        print(f"size check: {e}", file=sys.stderr)
    try:
        limit_alerts(state)
        save_measured(state, alerted_only=True)
    except Exception as e:  # noqa: BLE001
        print(f"storage limits: {e}", file=sys.stderr)
    return 0


