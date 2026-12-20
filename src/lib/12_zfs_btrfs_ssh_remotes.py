# --- ZFS SCANNING & MANAGEMENT HELPERS ---
ZFS_TUNING_PRESETS: dict[str, dict[str, str]] = {
    "sql_oltp": {
        "label": "SQL Database / OLTP (16K recordsize, noatime, lz4)",
        "props": {
            "recordsize": "16K",
            "atime": "off",
            "compression": "lz4",
            "logbias": "throughput",
        },
    },
    "vm_zvol": {
        "label": "VM / Block Storage Zvol (16K volblocksize, lz4)",
        "props": {
            "volblocksize": "16K",
            "compression": "lz4",
        },
    },
    "media_large": {
        "label": "Media / Large Files (1M recordsize, noatime, zstd)",
        "props": {
            "recordsize": "1M",
            "atime": "off",
            "compression": "zstd",
        },
    },
    "general_balanced": {
        "label": "General Purpose (lz4 compression, noatime)",
        "props": {
            "compression": "lz4",
            "atime": "off",
        },
    },
}


def _scan_run(cmd: list[str], timeout: int = 60) -> subprocess.CompletedProcess:
    """A listing for a page; a disk that stopped answering counts as a failed one — never a wait for ever."""
    try:
        return subprocess.run(cmd, capture_output=True, text=True, timeout=timeout)
    except subprocess.TimeoutExpired:
        return subprocess.CompletedProcess(cmd, 124, "", "no answer")


def scan_zfs_pools_and_datasets() -> dict:
    pools: list[dict] = []
    datasets: list[dict] = []

    if shutil.which("zpool"):
        res = _scan_run(["zpool", "list", "-H", "-o", "name,size,alloc,free,health"])
        if res.returncode == 0:
            for line in res.stdout.splitlines():
                parts = line.split("\t")
                if len(parts) >= 5:
                    pools.append({
                        "name": parts[0],
                        "size": parts[1],
                        "alloc": parts[2],
                        "free": parts[3],
                        "health": parts[4],
                    })

    if shutil.which("zfs"):
        res = _scan_run(["zfs", "list", "-H", "-t", "filesystem,volume", "-o", "name,type,used,avail,mountpoint,compression,recordsize,volblocksize"])
        if res.returncode == 0:
            for line in res.stdout.splitlines():
                parts = line.split("\t")
                if len(parts) >= 8:
                    datasets.append({
                        "name": parts[0],
                        "type": parts[1],
                        "used": parts[2],
                        "avail": parts[3],
                        "mountpoint": parts[4],
                        "compression": parts[5],
                        "recordsize": parts[6],
                        "volblocksize": parts[7],
                    })

    locked = zfs_locked_roots()
    for d in datasets:
        d["locked"] = any(d["name"] == r or d["name"].startswith(r + "/") for r in locked)
    for p in pools:
        p["locked"] = [r for r in locked if r == p["name"] or r.startswith(p["name"] + "/")]
    return {"pools": pools, "datasets": datasets}


def zfs_locked_roots() -> list[str]:
    """Encryption roots whose key isn't loaded: their data can't be read or written (backups and snapshot
    schedules that use it fail) until it's unlocked with its passphrase."""
    if not shutil.which("zfs"):
        return []
    return list(zfs_locked_info())


def zfs_locked_info() -> dict[str, list[str]]:
    """{locked encryption root: the mount points of its datasets} — one zfs call for everything."""
    if not shutil.which("zfs"):
        return {}
    rc, out = _run_quiet(["zfs", "get", "-H", "-o", "name,property,value", "-t", "filesystem,volume",
                          "keystatus,encryptionroot,mountpoint"], timeout=20)
    props: dict[str, dict[str, str]] = {}
    for line in out.splitlines() if rc == 0 else []:
        parts = line.split("\t")
        if len(parts) >= 3:
            props.setdefault(parts[0], {})[parts[1]] = parts[2]
    roots: dict[str, list[str]] = {}
    for name, p in props.items():
        if p.get("keystatus") == "unavailable":
            root = p.get("encryptionroot") if p.get("encryptionroot") not in (None, "", "-") else name
            mp = p.get("mountpoint", "")
            roots.setdefault(root, [])
            if mp.startswith("/"):
                roots[root].append(mp)
    return roots


def zfs_unlock_steps(roots: list[str]) -> list[list[str]]:
    """Unlock these encryption roots (each asks for its passphrase in the terminal), then mount what's in them."""
    script = ('for r in "$@"; do echo "🔓 $r"; zfs load-key -- "$r" || echo "   (not unlocked — wrong passphrase, '
              'or already unlocked)"; done; zfs mount -a')
    return [["sudo", "bash", "-c", script, "unlock", *roots]]


ZPOOL_BAD_STATES = ("FAULTED", "UNAVAIL", "REMOVED", "DEGRADED", "OFFLINE")


def zpool_members(status_text: str) -> list[tuple[str, str, bool]]:
    """The data disks of a pool from `zpool status -P` (full paths): [(device — or "guid|was-path" for a missing one,
    state, redundant)], failing ones first. redundant: it sits in a mirror / RAID-Z (the others hold its data);
    False = straight under the pool (single disk / stripe). Leaves out the pool's own line, disks being replaced right
    now, and cache / log / special / spare devices."""
    out = []
    in_config = False
    pool_indent = None
    section = "data"
    open_vdevs: list[tuple[int, str]] = []
    vdev_kind = None
    for line in status_text.splitlines():
        if line.strip().startswith("config:"):
            in_config = True
            continue
        if not in_config:
            continue
        if line.strip().startswith("errors:"):
            break
        if not line.strip() or line.strip().startswith("NAME"):
            continue
        indent = len(line) - len(line.lstrip())
        name = line.split()[0]
        if pool_indent is None:                 # the pool's own line
            pool_indent = indent
            continue
        if indent <= pool_indent:               # "logs", "cache", "special", "spares", "dedup" sections
            section = name
            continue
        if section in ("logs", "cache", "special", "spares", "dedup"):
            continue
        while open_vdevs and indent <= open_vdevs[-1][0]:     # (left a mirror / replacing-N …)
            open_vdevs.pop()
        if re.match(r"^(mirror|raidz[123]?|draid\S*|replacing|spare)-?\d*", name) and not name.startswith("/"):
            open_vdevs.append((indent, name))
            continue
        kinds = [k for _i, k in open_vdevs]
        if any(k.startswith(("replacing", "spare")) for k in kinds):
            continue                            # (being replaced right now, or a spare standing in)
        vdev_kind = next((k for k in kinds if not k.startswith(("replacing", "spare"))), None)
        m = re.match(r"\s+(/dev/\S+|\d{6,})\s+(ONLINE|FAULTED|UNAVAIL|REMOVED|DEGRADED|OFFLINE)\b(.*)", line)
        if not m:
            continue
        was = re.search(r"was (/dev/\S+)", m.group(3))
        if m.group(1).isdecimal() and not was:
            continue
        out.append((m.group(1) if not was else f"{m.group(1)}|{was.group(1)}", m.group(2), vdev_kind is not None))
    return sorted(out, key=lambda x: x[1] == "ONLINE")


def zpool_member_disks(status_texts: list[str], rows: list[dict]) -> set[str]:
    """The whole disks (kernel paths) that hold any data of the given pools — a new disk for a replace must not be
    one of them, nor a partition on one (two "copies" on one disk aren't two copies)."""
    by_path = {d["path"]: d for d in rows}
    disks = set()
    for txt in status_texts:
        for dev in re.findall(r"(/dev/\S+)", txt):
            k = os.path.realpath(dev)
            d = by_path.get(k)
            while d and d.get("parent") and d["parent"] in by_path:
                d = by_path[d["parent"]]
            disks.add(d["path"] if d else k)
    return disks


ZFS_SIZE_RE = re.compile(r"^(none|\d+(\.\d+)?[KMGTP]?)$", re.I)


def zfs_size_bytes(s: str) -> float:
    """'500G' → bytes; 'none' / '-' / '' → infinity (no limit)."""
    s = (s or "").strip().upper().rstrip("B").replace("I", "")
    if s in ("", "NONE", "-"):
        return float("inf")
    m = re.fullmatch(r"(\d+(?:\.\d+)?)([KMGTP]?)", s)
    return float(m.group(1)) * 1024 ** " KMGTP".index(m.group(2) or " ") if m else float("inf")


def zfs_limits_order(cur_quota: str, new: dict) -> list[tuple[str, str]]:
    """The order ZFS accepts: a reservation can't go above the quota — so a quota that grows goes first, one that
    shrinks goes last (after the reservation came down)."""
    items = list(new.items())
    grows = zfs_size_bytes(new.get("quota", cur_quota)) >= zfs_size_bytes(cur_quota)
    return sorted(items, key=lambda kv: (kv[0] == "quota") != grows)


def zfs_dataset_users(state: dict, ds: dict, mounts: list[str] | None = None) -> list[str]:
    """What uses a dataset (its folder or its name): backup / sync jobs, snapshot schedules, replications. mounts:
    every folder involved (the datasets inside it too, when it's deleted)."""
    name = ds["name"]
    out = []
    for mp in (mounts if mounts is not None else [_real_mount(name, ds.get("mountpoint") or "")]):
        if not mp.startswith("/"):
            continue
        under = lambda p: bool(p) and (os.path.realpath(os.path.expanduser(p)) == mp or      # noqa: E731
                                       os.path.realpath(os.path.expanduser(p)).startswith(mp.rstrip("/") + "/"))
        for kind, j in all_jobs(state):
            places = []
            if kind in ("restic", "borg", "kopia", "tar"):
                places = job_sources(j) + [r["repo"] for r in restic_repos(j)]
            elif kind == "backrest":
                places = list(j.get("paths") or [])
            elif kind == "sync":
                places = [j.get("source", "")] + sync_dests(j)
            if any(under(p) for p in places if isinstance(p, str) and p.startswith(("/", "~"))):
                who = f"{kind} job '{j.get('plan_id') or j.get('name') or j.get('label') or j.get('id')}' (by folder)"
                if who not in out:
                    out.append(who)
    for j in state.get("snapshot_jobs", []):
        if j.get("target") == name or str(j.get("target", "")).startswith(name + "/"):
            out.append(f"snapshot schedule '{j.get('name')}' (by name)")
    for j in state.get("replications", []):
        if j.get("source") == name or str(j.get("source", "")).startswith(name + "/"):
            out.append(f"replication '{j.get('name')}' (by name)")
    try:                      # a volume that's a virtual machine's disk (/dev/zvol/<dataset>)
        for vm in vm_inventory():
            if any(str(d.get("path", "")) == f"/dev/zvol/{name}" or str(d.get("path", "")).startswith(f"/dev/zvol/{name}/")
                   for d in vm.get("disks", [])):
                out.append(f"virtual machine '{vm['name']}' (its disk)")
    except Exception:  # noqa: BLE001
        debug_swallowed("zfs_dataset_users: VM disks")
    return out


def _real_mount(name: str, mp: str) -> str:
    """Where a dataset is really mounted: its mountpoint, or for 'legacy' the folder /proc/self/mounts names."""
    if mp.startswith("/"):
        return mp
    try:
        for ln in Path("/proc/self/mounts").read_text().splitlines():
            f = ln.split()
            if len(f) >= 3 and f[0] == name and f[2] == "zfs":
                return re.sub(r"\\([0-7]{3})", lambda x: chr(int(x.group(1), 8)), f[1])
    except OSError:
        pass
    return ""


def zfs_destroy_plan(name: str) -> dict:
    """What deleting a dataset takes with it (`zfs destroy -r`): every dataset inside it (with the folder each is
    really mounted at) and its snapshots. counted=False when it couldn't be read — then the screen says so."""
    rc, out = _run_quiet(["zfs", "list", "-H", "-r", "-o", "name,mountpoint", "-t", "filesystem,volume", name],
                         timeout=120)
    rc2, out2 = _run_quiet(["zfs", "list", "-H", "-r", "-o", "name", "-t", "snapshot", name], timeout=120)
    sets = [ln.split("\t", 1) for ln in out.splitlines() if "\t" in ln] if rc == 0 else []
    return {"children": [n for n, _m in sets if n != name],
            "mounts": [m for m in (_real_mount(n, mp) for n, mp in sets) if m],
            "snapshots": len([x for x in out2.splitlines() if x.strip()]) if rc2 == 0 else 0,
            "counted": rc == 0 and rc2 == 0}


def get_zfs_dataset_properties(dataset_name: str) -> dict[str, str]:
    if not shutil.which("zfs"):
        return {}
    res = subprocess.run(
        [
            "zfs", "get", "-H", "-o", "property,value",
            "mountpoint,compression,recordsize,volblocksize,atime,logbias,sync,primarycache",
            dataset_name,
        ],
        capture_output=True,
        text=True,
    )
    props: dict[str, str] = {}
    if res.returncode == 0:
        for line in res.stdout.splitlines():
            parts = line.split("\t", 1)
            if len(parts) == 2:
                props[parts[0].strip()] = parts[1].strip()
    return props


def create_zfs_item(
    name: str,
    kind: str = "filesystem",
    size: str = "",
    mountpoint: str = "",
    compression: str = "lz4",
) -> tuple[bool, str]:
    if not shutil.which("zfs"):
        return False, "zfs binary not found"
    cmd = ["zfs", "create"]
    if kind == "volume":
        if not size:
            return False, "Volume size (e.g. 20G) is required for a ZFS volume."
        cmd.extend(["-V", size])
    if compression and compression != "default":
        cmd.extend(["-o", f"compression={compression}"])
    if kind == "filesystem" and mountpoint:
        cmd.extend(["-o", f"mountpoint={mountpoint}"])
    cmd.append(name)

    res = subprocess.run(cmd, capture_output=True, text=True)
    if res.returncode == 0:
        return True, f"Created ZFS {kind} '{name}'."
    err = (res.stderr or res.stdout).strip()
    if "permission" in err.lower():
        res2 = subprocess.run(["sudo", "-n", *cmd], capture_output=True, text=True)
        if res2.returncode == 0:
            return True, f"Created ZFS {kind} '{name}' (via sudo)."
        err = (res2.stderr or res2.stdout).strip()
    return False, f"Failed to create ZFS {kind} '{name}': {err}"


def apply_zfs_properties(dataset_name: str, props: dict[str, str]) -> tuple[bool, str]:
    if not shutil.which("zfs"):
        return False, "zfs binary not found"
    if not props:
        return True, "No properties to update."

    cmds = [["zfs", "set", f"{k}={v}", dataset_name] for k, v in props.items() if v]
    for cmd in cmds:
        res = subprocess.run(cmd, capture_output=True, text=True)
        if res.returncode != 0:
            err = (res.stderr or res.stdout).strip()
            if "permission" in err.lower():
                res2 = subprocess.run(["sudo", "-n", *cmd], capture_output=True, text=True)
                if res2.returncode != 0:
                    return False, f"Failed {' '.join(cmd)}: {(res2.stderr or res2.stdout).strip()}"
            else:
                return False, f"Failed {' '.join(cmd)}: {err}"
    return True, f"Updated {len(cmds)} property setting(s) on '{dataset_name}'."


# --- BTRFS SCANNING & MANAGEMENT HELPERS ---
BTRFS_TUNING_PRESETS: dict[str, dict] = {
    "sql_oltp": {
        "label": "SQL Database / OLTP (nodatacow, noatime)",
        "props": {"nodatacow": "true"},
        "mount_opts": "noatime,nodatacow",
    },
    "vm_images": {
        "label": "VM / Large Disk Images (nodatacow, noatime)",
        "props": {"nodatacow": "true"},
        "mount_opts": "noatime,nodatacow",
    },
    "general_zstd": {
        "label": "General / Compressed (compress=zstd:3, noatime)",
        "props": {"compression": "zstd:3"},
        "mount_opts": "noatime,compress=zstd:3",
    },
    "default_clean": {
        "label": "Standard / Default (noatime)",
        "props": {},
        "mount_opts": "noatime",
    },
}


def scan_btrfs_filesystems_and_subvolumes() -> dict:
    filesystems: list[dict] = []
    subvolumes: list[dict] = []

    if not shutil.which("btrfs"):
        return {"filesystems": filesystems, "subvolumes": subvolumes}

    res_fs = _scan_run(["btrfs", "filesystem", "show"])
    if res_fs.returncode == 0:
        cur_uuid = ""
        cur_total = "-"
        cur_used = "-"
        devs: list[str] = []
        for line in res_fs.stdout.splitlines():
            m_hdr = re.match(r"^Label:\s*(.*?)\s+uuid:\s*([0-9a-fA-F-]+)", line)
            if m_hdr:
                if cur_uuid:
                    filesystems.append({
                        "uuid": cur_uuid,
                        "total": cur_total,
                        "used": cur_used,
                        "devices": ", ".join(devs) or "-",
                    })
                cur_uuid = m_hdr.group(2)
                cur_total = "-"
                cur_used = "-"
                devs = []
                continue
            m_tot = re.search(r"Total devices\s+\d+\s+FS bytes used\s+([0-9.]+[KMGTP]?i?B?)", line)
            if m_tot:
                cur_used = m_tot.group(1)
            m_dev = re.search(r"devid\s+\d+\s+size\s+([^\s]+)\s+used\s+([^\s]+)\s+path\s+(.+)$", line)
            if m_dev:
                cur_total = m_dev.group(1)
                devs.append(m_dev.group(3).strip())
        if cur_uuid:
            filesystems.append({
                "uuid": cur_uuid,
                "total": cur_total,
                "used": cur_used,
                "devices": ", ".join(devs) or "-",
            })

    btrfs_mounts: list[dict] = []
    if Path("/proc/mounts").exists():
        for line in Path("/proc/mounts").read_text(errors="replace").splitlines():
            parts = line.split()
            if len(parts) >= 4 and parts[2] == "btrfs":
                mp = _decode_proc_mount_path(parts[1])
                opts = parts[3]
                m_sv = re.search(r"subvolid=(\d+)", opts)
                m_path = re.search(r"(?:^|,)subvol=([^,]*)", opts)
                btrfs_mounts.append({
                    "device": parts[0],
                    "mountpoint": mp,
                    "opts": opts,
                    "subvolid": m_sv.group(1) if m_sv else "",
                    "subvol": m_path.group(1) if m_path else "/",
                })

    # `btrfs subvolume list -p -u` prints e.g.
    #   ID 256 gen 812 parent 5 top level 5 uuid 1f0e... path @home
    # The original regex required a non-existent "gc N" field, so nothing ever matched.
    # Extra columns are tolerated in case a btrfs-progs version adds some.
    row_re = re.compile(
        r"^ID\s+(\d+)\s+gen\s+\d+\s+(?:cgen\s+\d+\s+)?parent\s+(\d+)\s+top level\s+(\d+)"
        r"(?:\s+\S+\s+\S+)*?\s+uuid\s+([0-9a-fA-F-]+)\s+path\s+(.+)$"
    )
    seen_devices: set[str] = set()
    for bm in btrfs_mounts:
        mp = bm["mountpoint"]
        if bm["device"] in seen_devices:
            continue  # one listing per filesystem is enough; it covers all subvolumes
        seen_devices.add(bm["device"])
        res_sv = subprocess.run(
            ["btrfs", "subvolume", "list", "-p", "-u", mp],
            capture_output=True,
            text=True,
        )
        if res_sv.returncode != 0:
            err = (res_sv.stderr or res_sv.stdout).strip()
            subvolumes.append({
                "id": "-", "parent_id": "-", "root_mount": mp, "mountpoint": "-",
                "path": f"(listing failed: {err[:60]} — needs root?)", "uuid": "",
                "device": bm["device"], "error": True,
            })
            continue
        for line in res_sv.stdout.splitlines():
            m_row = row_re.match(line.strip())
            if not m_row:
                continue
            sv_id, parent_id, _, uuid_str, rel_path = m_row.groups()
            matched_mp = next(
                (x["mountpoint"] for x in btrfs_mounts
                 if x["subvolid"] == sv_id and x["device"] == bm["device"]),
                "-",
            )
            subvolumes.append({
                "id": sv_id,
                "parent_id": parent_id,
                "root_mount": mp,
                "mountpoint": matched_mp,
                "path": rel_path.strip(),
                "uuid": uuid_str,
                "device": bm["device"],
            })

    return {"filesystems": filesystems, "subvolumes": subvolumes, "mounts": btrfs_mounts}


def _run_maybe_sudo(cmd: list[str]) -> subprocess.CompletedProcess:
    """Run as the user; on a permission error retry with non-interactive sudo.

    The app primes sudo credentials (sudo -v, outside the TUI) before calling helpers
    that use this, so `sudo -n` never blocks on a hidden password prompt.
    """
    res = subprocess.run(cmd, capture_output=True, text=True, env={**os.environ, "LC_ALL": "C", "LANGUAGE": ""})
    if res.returncode == 0:
        return res
    err = (res.stderr or res.stdout).lower()
    if any(k in err for k in ("permission", "not permitted", "only root", "must be superuser")):
        return subprocess.run(["sudo", "-n", *cmd], capture_output=True, text=True)
    return res


def _mkdir_maybe_sudo(path: Path) -> tuple[bool, str]:
    try:
        path.mkdir(parents=True, exist_ok=True)
        return True, ""
    except PermissionError:
        res = subprocess.run(["sudo", "-n", "mkdir", "-p", str(path)], capture_output=True, text=True)
        if res.returncode == 0:
            return True, ""
        return False, (res.stderr or res.stdout).strip() or f"Permission denied creating {path}"
    except OSError as e:
        return False, str(e)


def create_btrfs_subvolume(
    parent_mount: str,
    subvol_name: str,
    mountpoint: str = "",
    device: str = "",
    parent_subvol: str = "/",
) -> tuple[bool, str]:
    if not shutil.which("btrfs"):
        return False, "btrfs binary not found"
    target = Path(parent_mount) / subvol_name.lstrip("/")
    ok_dir, err_dir = _mkdir_maybe_sudo(target.parent)
    if not ok_dir:
        return False, f"Cannot create parent directory '{target.parent}': {err_dir}"
    res = _run_maybe_sudo(["btrfs", "subvolume", "create", str(target)])
    if res.returncode != 0:
        return False, f"Failed to create subvolume '{target}': {(res.stderr or res.stdout).strip()}"

    if mountpoint:
        if not device:
            return False, f"Created subvolume '{target}', but its device is unknown so it wasn't mounted."
        rel = "/".join(p for p in (parent_subvol.strip("/"), subvol_name.strip("/")) if p)
        ok_m, msg_m = set_btrfs_subvolume_mountpoint(device, rel, mountpoint, persist_fstab=False)
        if not ok_m:
            return False, f"Created subvolume '{target}', but mount failed: {msg_m}"
        return True, f"Created subvolume '{target}' and mounted at '{mountpoint}'."
    return True, f"Created Btrfs subvolume '{target}'."


def _fs_uuid_for_device(device: str) -> str:
    if not shutil.which("findmnt"):
        return ""
    res = subprocess.run(["findmnt", "-n", "-o", "UUID", "--source", device],
                         capture_output=True, text=True)
    lines = res.stdout.split()
    return lines[0] if res.returncode == 0 and lines else ""


def set_btrfs_subvolume_mountpoint(
    device: str,
    subvol_rel: str,
    mountpoint: str,
    mount_opts: str = "defaults",
    persist_fstab: bool = False,
) -> tuple[bool, str]:
    """Mount a subvolume by device + subvol= option.

    `mount /some/dir /mnt/x` (what the original code did) fails with "not a block device";
    a subvolume has to be mounted from the filesystem's device with -o subvol=<path>.
    """
    if not shutil.which("mount"):
        return False, "mount binary not found"
    mp_path = Path(os.path.expanduser(mountpoint))
    ok_dir, err_dir = _mkdir_maybe_sudo(mp_path)
    if not ok_dir:
        return False, f"Cannot create mountpoint '{mp_path}': {err_dir}"

    clean_opts = [o for o in mount_opts.split(",") if o and o != "defaults"
                  and not o.startswith(("subvol=", "subvolid="))]
    full_opts = ",".join([f"subvol=/{subvol_rel.strip('/')}", *clean_opts])
    res = _run_maybe_sudo(["mount", "-o", full_opts, device, str(mp_path)])
    if res.returncode != 0:
        return False, f"Mount failed: {(res.stderr or res.stdout).strip()}"

    if persist_fstab:
        uuid = _fs_uuid_for_device(device)
        source = f"UUID={uuid}" if uuid else device
        # (saved like every other entry: checked, escaped, never joined to the file's last line — and with nofail, or a drive
        # that's unplugged stops the next start)
        opts = full_opts if {"nofail", "noauto"} & set(full_opts.split(",")) else full_opts + ",nofail"
        try:
            base = read_fstab()
            if base is None:
                return True, f"Mounted at '{mp_path}', but /etc/fstab couldn't be read, so it isn't mounted at the next start."
            if not any(e["file"] == str(mp_path) and not e["disabled"] for e in parse_fstab(base)):
                good, msg = apply_fstab(fstab_with(base, {"spec": source, "file": str(mp_path), "type": "btrfs", "options": opts,
                                                          "dump": "0", "pass": "0", "label": ""}), base)
                if not good:
                    return True, f"Mounted at '{mp_path}', but /etc/fstab wasn't changed: {msg[:400]}"
        except Exception as e:
            return True, f"Mounted at '{mp_path}', but could not update /etc/fstab: {e}"

    return True, f"Mounted subvolume '/{subvol_rel.strip('/')}' at '{mp_path}' ({full_opts})."


def apply_btrfs_properties(target_path: str, props: dict[str, str]) -> tuple[bool, str]:
    if not shutil.which("btrfs"):
        return False, "btrfs binary not found"
    if not props:
        return True, "No Btrfs properties to update."

    notes: list[str] = []
    for k, v in props.items():
        if k == "nodatacow" and v.lower() in ("true", "1", "yes", "on"):
            if not shutil.which("chattr"):
                return False, "chattr not found (install e2fsprogs) — needed for nodatacow."
            cmd = ["chattr", "+C", target_path]
            notes.append("+C only affects files created after this point")
        else:
            cmd = ["btrfs", "property", "set", target_path, k, v]
        res = _run_maybe_sudo(cmd)
        if res.returncode != 0:
            return False, f"Failed {' '.join(cmd)}: {(res.stderr or res.stdout).strip()}"
    suffix = f" ({'; '.join(notes)})" if notes else ""
    return True, f"Applied {len(props)} Btrfs setting(s) on '{target_path}'{suffix}."


# --- SSH KEY DISCOVERY ---
def list_local_ssh_pubkeys() -> list[dict]:
    keys: list[dict] = []
    if not SSH_DIR.exists():
        return keys
    preferred = ["id_ed25519.pub", "id_ecdsa.pub", "id_rsa.pub"]
    pub_files = sorted(
        SSH_DIR.glob("*.pub"),
        key=lambda p: (0 if p.name in preferred else 1, p.name),
    )
    for pub in pub_files:
        priv = pub.with_suffix("")
        if priv.exists():
            try:
                pub_line = pub.read_text(errors="replace").strip()
                parts = pub_line.split()
                key_type = parts[0] if parts else "ssh-key"
                comment = " ".join(parts[2:])
            except Exception:
                key_type = "ssh-key"
                comment = ""
            keys.append({
                "pub_path": str(pub),
                "priv_path": str(priv),
                "name": priv.name,
                "key_type": key_type,
                "comment": comment,
            })
    return keys


# --- REMOTE REFERENCE FINDER ---
def _remote_prefix(remote_name: str) -> str:
    return remote_name if remote_name.endswith(":") else f"{remote_name}:"


def zfs_is_encrypted(dataset: str) -> bool | None:
    """An encrypted dataset (its snapshots are sent as they are, with -w: without it the file would be readable).
    None = ZFS didn't answer."""
    rc, out = _run_quiet(["zfs", "get", "-H", "-o", "value", "encryption", dataset], timeout=15)
    if rc != 0:
        return False if "invalid property" in out else None      # (older ZFS doesn't know the word: no encryption there)
    return out.strip() not in ("", "off", "-")


# these name an rclone remote only as rclone:NAME:… — a bare "b2:bucket" is restic's own way to write an address, "nas:/srv" is Borg's
# for a computer
RCLONE_PREFIX_KINDS = {"restic", "backrest", "borg", "kopia"}


def _spec_uses_remote(spec: str, prefix: str, kind: str) -> bool:
    """Is this ONE address on the rclone remote "NAME:"? kind: the sort of job it's of (a sync, mount or tar job writes NAME:… alone)."""
    a = str(spec or "").strip()
    if a.startswith("rclone:"):
        a = a[len("rclone:"):]
    elif kind in RCLONE_PREFIX_KINDS:
        return False
    return a.startswith((prefix, prefix[:-1] + ","))      # ("NAME,option=x:path": the same remote with a setting of its own)


def find_remote_dependents(state: dict, remote_name: str) -> dict:
    prefix = _remote_prefix(remote_name)
    affected_mounts = [
        m for m in state.get("mounts", [])
        if _spec_uses_remote(m.get("remote", ""), prefix, "mount")
    ]
    affected_syncs = []
    for idx, s in enumerate(state.get("syncs", [])):
        if any(_spec_uses_remote(x, prefix, "sync") for x in [s.get("source", ""), *sync_dests(s)]):
            affected_syncs.append((idx, s))
    # (every destination of a job — an extra one on this remote counts too)
    affected_restic = [
        rj for rj in state.get("restic_jobs", [])
        if any(_spec_uses_remote(r.get("repo", ""), prefix, "restic") for r in restic_repos(rj))
    ]
    affected_backups = [
        bj for bj in state.get("backup_jobs", [])
        if any(_spec_uses_remote(r.get("repo", ""), prefix, bj.get("engine", "borg")) for r in restic_repos(bj))
    ]
    return {
        "remote": prefix,
        "mounts": affected_mounts,
        "syncs": affected_syncs,
        "restic": affected_restic,
        "backups": affected_backups,
        # (named only: removing the remote with its jobs leaves these two alone)
        "backrest": [bj for bj in state.get("backrest_jobs", [])
                     if any(_uses_own_rclone_conf(d) and _spec_uses_remote(d.get("uri") or "", prefix, "backrest") for d in br_dests(bj))],
        "cfgbak": [cj for cj in state.get("cfgbak_jobs", [])
                   if any(str(d.get("source") or "").rstrip(":") == prefix.rstrip(":") for d in cj.get("dests") or [])],
    }



# --- renaming an rclone remote: carry every job, mount and script over to the new name ---
def _remote_ref_re(old: str, others=()) -> re.Pattern:
    """others: the other remotes' names — 'my drive:' isn't 'drive:' (a name may have spaces)."""
    # 'old:' at the start of a location, after a comma / space / quote, or after 'rclone:' (restic repositories)
    # (never restic's own "sftp:HOST:": that's a computer's name, which a remote may share)
    longer = {o.rstrip(":")[:-len(old)] for o in others if o.rstrip(":").endswith(old) and o.rstrip(":") != old}
    return re.compile(r"(?<![\w.@-])(?<!sftp:)" + "".join(f"(?<!{re.escape(p)})" for p in sorted(longer)) +
                      re.escape(old) + r":")


def job_with_remote(kind: str, job: dict, old: str, new: str, others=()) -> dict:
    """A copy of the job with the rclone remote old called new, wherever it names it: addresses, and commands that run rclone.
    The same as it was: the job doesn't use that remote. others: the remotes' names (see _remote_ref_re)."""
    rx, to = _remote_ref_re(old, others), new.replace("\\", "\\\\") + ":"
    pre = re.compile(r"(?<![\w.-])rclone:" + re.escape(old) + r"(?=[:,])")

    def text(s: str) -> str:
        if re.search(r"(^|[\s/;&|(])rclone\s", s):      # (a command)
            return rx.sub(to, s)
        if kind in RCLONE_PREFIX_KINDS:
            return pre.sub("rclone:" + to[:-1], s)
        if s.startswith(("/", "~")):                  # (a folder here may have "nas:" in its name)
            return s
        return new + s[len(old):] if s.startswith(old + ",") else rx.sub(to, s)

    def walk(o):
        if isinstance(o, str):
            return text(o)
        if isinstance(o, list):
            return [walk(x) for x in o]
        return {k: walk(v) for k, v in o.items()} if isinstance(o, dict) else o
    upd = walk(job)
    if kind == "sync":      # (the joined text of several places: each on its own)
        was = sync_dests(job)
        now = [text(d) for d in was]
        upd["dest"] = ",".join(now) if now != was else job.get("dest", "")
        if upd["dest"] == "" and "dest" not in job:
            del upd["dest"]
    return upd


def _uses_own_rclone_conf(job: dict) -> bool:
    rc = job.get("rclone_conf")
    if not rc:
        return True
    try:
        return Path(rc).resolve() == rclone_config_path().resolve()
    except OSError:
        return False


def rclone_conf_sections(text: str) -> dict[str, str]:
    """{remote name: its section text, header included} from an rclone.conf."""
    out, cur, buf = {}, None, []
    for line in text.splitlines():
        m = re.match(r"^\[([^\]]+)\]\s*$", line)
        if m:
            if cur is not None:
                out[cur] = "\n".join(buf).rstrip() + "\n"
            cur, buf = m.group(1), [line]
        elif cur is not None:
            buf.append(line)
    if cur is not None:
        out[cur] = "\n".join(buf).rstrip() + "\n"
    return out


def read_maybe_root(path: str) -> str | None:
    try:
        return Path(path).read_text()
    except PermissionError:
        rc, out = _run_quiet(["sudo", "-n", "cat", path], timeout=10)
        return out if rc == 0 else None
    except OSError:
        return None


def rclone_conf_encrypted(text: str) -> bool:
    return "RCLONE_ENCRYPT_V0:" in (text or "")


def br_confs_with_remote(state: dict, name: str) -> dict[str, list[str]]:
    """Backrest plans that use their own rclone.conf which has this remote: {conf path: [plan names]}."""
    out: dict[str, list[str]] = {}
    for j in state.get("backrest_jobs", []):
        if _uses_own_rclone_conf(j) or not _spec_uses_remote(j.get("uri") or "", name + ":", "backrest"):
            continue
        t = read_maybe_root(j["rclone_conf"])
        if t and name in rclone_conf_sections(t):
            out.setdefault(j["rclone_conf"], []).append(j["name"])
    return out



def rclone_conf_rename(path: str, old: str, new: str, copy: bool = False, sudo: bool = False) -> tuple[bool, str]:
    """Rename (or copy) a remote by editing rclone.conf — rclone has no non-interactive rename / copy command.
    A backup of the file is kept as <file>.bak-backupmanager."""
    text = read_maybe_root(path) if sudo else (Path(path).read_text() if Path(path).exists() else None)
    if text is None:
        return False, f"couldn't read {path}"
    if rclone_conf_encrypted(text):
        return False, "the rclone config is password-protected — rename it with the classic 'rclone config'"
    secs = rclone_conf_sections(text)
    if old not in secs:
        return False, f"there's no remote called {old} in {path}"
    if new in secs:
        return False, f"a remote called {new} already exists in {path}"
    hdr = re.compile(r"^\[" + re.escape(old) + r"\]\s*$", re.M)
    if copy:
        body = secs[old].split("\n", 1)[1] if "\n" in secs[old] else ""
        out = text.rstrip("\n") + f"\n\n[{new}]\n{body}"
    else:
        out = hdr.sub(f"[{new}]", text, count=1)
    out = out if out.endswith("\n") else out + "\n"
    if sudo:
        # (as root only in a folder that's root's alone — anyone who can write beside the file could put a link where
        # the copy or the file goes, and root would write through it: rename it there with 'rclone config' instead)
        # (the file exactly where it is — no link on the way (it could be pointed elsewhere between this check and
        # root writing), and every folder up to / root's alone, as root sees it)
        rr = subprocess.run(["sudo", "-n", "realpath", "-e", "--", path], capture_output=True, text=True)
        if rr.returncode != 0 or rr.stdout.strip() != os.path.abspath(path) or \
                not root_safe_dir_as_root(str(Path(path).parent)):
            return False, (f"{path} goes through a link, or {Path(path).parent} isn't root's alone (or sudo isn't at "
                           "hand), so backupmanager won't change it as root — rename the remote there with 'rclone config'")
        subprocess.run(["sudo", "-n", "cp", "-p", "--remove-destination", path, path + ".bak-backupmanager"],
                       capture_output=True)
        st = subprocess.run(["sudo", "-n", "stat", "-c", "%a %u %g", path], capture_output=True, text=True).stdout.split()
        ok, err = _sudo_install_file(out, Path(path), st[0] if st else "600")
        if ok and len(st) == 3:
            subprocess.run(["sudo", "-n", "chown", "-h", f"{st[1]}:{st[2]}", path], capture_output=True)
        return ok, err or ("copied" if copy else "renamed")
    p = Path(path)
    shutil.copy2(p, str(p) + ".bak-backupmanager")
    put_file(p, out, None)
    return True, "copied" if copy else "renamed"



def br_adopt_user_conf(job: dict, new_name: str | None = None) -> tuple[bool, str]:
    """Point a Backrest plan at this computer's rclone config: copy its remote from Backrest's rclone.conf into
    yours (identical one already there → just use it; a different one with that name → copy it as NAME-backrest).
    Changes the job dict and your rclone.conf only; the caller re-installs the plan."""
    if _uses_own_rclone_conf(job):
        return True, "already uses this computer's rclone config"
    m = re.match(r"^rclone:([^:]+):", job.get("uri", ""))
    if not m:
        return True, "not an rclone repository"
    remote = m.group(1)
    theirs = read_maybe_root(job["rclone_conf"])
    if theirs is None:
        return False, f"couldn't read {job['rclone_conf']}"
    mine_path = rclone_config_path()
    mine = mine_path.read_text() if mine_path.exists() else ""
    if rclone_conf_encrypted(theirs) or rclone_conf_encrypted(mine):
        return False, "an rclone config is password-protected — copy the remote by hand with 'rclone config'"
    sec = rclone_conf_sections(theirs).get(remote)
    if not sec:
        return False, f"{job['rclone_conf']} has no remote called {remote}"
    if why := root_conf_problem(mine.encode("utf-8", "surrogateescape")):      # (the plan would be refused with it: asked before anything changes)
        return False, f"your rclone config can't go to root as it is: {why}"
    have = rclone_conf_sections(mine)
    norm = lambda t: "\n".join(sorted(ln.strip() for ln in t.splitlines()[1:] if ln.strip()))  # noqa: E731
    name = remote
    if remote in have and norm(have[remote]) != norm(sec):
        name = new_name or f"{remote}-backrest"
        i = 2
        while not new_name and name in have and norm(have[name]) != norm(sec):
            name, i = f"{remote}-backrest{i}", i + 1
    if name not in have:
        body = sec.split("\n", 1)[1] if "\n" in sec else ""
        copied = f"[{name}]\n{body}".encode("utf-8", "surrogateescape")
        # (renamed here: what you allowed for it under its old name is the same setting)
        ROOT_RCLONE_OK.update(rclone_setting_id(r, k, v) for r, k, v in root_conf_check(copied)[1] if rclone_setting_id(remote, k, v) in rclone_agreed())
        if why := root_conf_problem(copied):
            return False, f"its remote can't go to root from your config: {why}"
        mine_path.parent.mkdir(parents=True, exist_ok=True)
        if mine_path.exists():
            shutil.copy2(mine_path, str(mine_path) + ".bak-backupmanager")
        text = mine.rstrip("\n") + ("\n\n" if mine.strip() else "") + f"[{name}]\n{body}"
        put_file(mine_path, text if text.endswith("\n") else text + "\n")
        mine = mine_path.read_text()
    if name != remote:
        upd = job_with_remote("backrest", job, remote, name, rclone_conf_sections(theirs))
        job.clear()
        job.update(upd)
    job["rclone_conf"] = str(mine_path)
    return True, (f"uses your remote {name}:" + (" (copied from Backrest's config)" if name not in have else "")
                  + (f" — renamed from {remote}: because yours already has a different {remote}:" if name != remote
                     else ""))



def br_test_repo(job: dict) -> tuple[bool, str]:
    """As the plan would run (root, its rclone config): can rclone reach the remote, is there a restic repository
    there, and does the password open it?"""
    m = re.match(r"^rclone:(.+)$", job.get("uri", ""))
    if not m:
        return True, "not an rclone repository"
    rpath = m.group(1)
    # root's own copy of the rclone config (never a file your user can change); none set: root's own config, as
    # the plan's script uses it
    why = root_restic_problem(br_split_flags(job.get("repo_flags")), job["uri"])
    if not why:
        ok, why = br_ensure_root_files(job, refresh=True)
        why = "" if ok else why
    if why:
        return False, why
    conf = br_rclone_conf(job) if job.get("rclone_conf") else ""
    root = [] if os.geteuid() == 0 else ["sudo", "-n"]
    rc, out = _run_quiet(root + (["env", f"RCLONE_CONFIG={conf}"] if conf else []) +
                         ["rclone", "lsf", "--max-depth", "1", rpath], timeout=90)
    if rc != 0:
        return False, f"rclone can't reach {rpath}:\n{out.strip()[-600:]}"
    entries = set(out.split())
    if "config" not in entries or not ({"keys/", "data/", "snapshots/", "index/"} & entries):
        return False, (f"the remote works, but there's no restic repository at {rpath} "
                       f"(it holds: {', '.join(sorted(entries)[:12]) or 'nothing'})")
    secret = str(BR_SECRET_DIR / job["name"])
    inner = ("unset RCLONE_CONFIG; "
             f"if [ -f {shlex.quote(secret + '.env')} ]; then set -a; . {shlex.quote(secret + '.env')}; set +a; fi; "
             + (f"export RCLONE_CONFIG={shlex.quote(conf)}; " if conf else "") +
             f"export RESTIC_REPOSITORY={shlex.quote(job['uri'])} "
             f"RESTIC_PASSWORD_FILE={shlex.quote(secret + '.pass')} RESTIC_CACHE_DIR={shlex.quote(BR_CACHE_DIR)}; "
             f"exec restic {' '.join(shlex.quote(f) for f in br_split_flags(job.get('repo_flags')))} snapshots --json --latest 1")
    rc, out = _run_quiet(root + ["bash", "-s"], timeout=180, input=inner)   # on stdin: the address may hold a login
    if rc != 0:
        return False, f"the repository is there, but restic couldn't open it:\n{out.strip()[-600:]}"
    try:
        snaps = json.loads(out[out.index("["):]) if "[" in out else []
    except ValueError:
        snaps = []
    last = (snaps[-1].get("time", "")[:16].replace("T", " ") if snaps else "")
    return True, f"rclone reached {rpath}, found the restic repository and opened it" + \
        (f" (newest snapshot {last})" if last else "")



def rename_remote_everywhere(state: dict, old: str, new: str, root_ok: bool,
                             also_confs: set[str] | frozenset = frozenset()) -> list[str]:
    """After `rclone config rename old new`: update mounts, sync jobs, backup jobs (and their scripts,
    timers, kopia connections, check scripts) and config-backup destinations. Returns a report."""
    old, new = old.rstrip(":"), new.rstrip(":")
    names = rclone_conf_sections(read_maybe_root(str(rclone_config_path())) or "")
    rx = _remote_ref_re(old, names)
    report: list[str] = []

    def changed(kind: str, item: dict) -> tuple[dict, bool]:
        upd = job_with_remote(kind, item, old, new, names)
        return upd, upd != item

    # mounts: rewrite the unit and restart it
    for i, m in enumerate(state.get("mounts", [])):
        m = mount_with_own_flags(m)
        upd, ch = changed("mount", m)
        if ch:
            rewrite_mount(state, i, upd, f"{old}: is called {new}: now", report)
    # sync jobs: tear the old one down and apply the new one (cron line, real-time service, script)
    for i, j in enumerate(state.get("syncs", [])):
        upd, ch = changed("sync", j)
        if not ch:
            continue
        if upd.get("trigger") == "cron-root" and not root_ok:
            report.append(f"⚠️ sync {j.get('label') or j['id']}: runs as root — open its Edit form and Save once")
        state["syncs"][i] = upd
        ok, msg = apply_sync_job(state, upd, j)
        report.append(("✅ " if ok else "❌ ") + f"sync {upd.get('label') or upd['id']}: {msg}")
    # restic jobs
    for i, j in enumerate(state.get("restic_jobs", [])):
        upd, ch = changed("restic", j)
        if not ch:
            continue
        state["restic_jobs"][i] = upd
        ok, msg = generate_restic_backup_files(upd, state)
        if (upd.get("check") or {}).get("enabled"):
            install_check("restic", upd, state)
        report.append(("✅ " if ok else "❌ ") + f"restic job {upd['name']}: script regenerated")
    # borg / kopia / tar jobs
    for i, j in enumerate(state.get("backup_jobs", [])):
        upd, ch = changed(j.get("engine", "borg"), j)
        if not ch:
            continue
        eng = j.get("engine", "borg")
        if eng == "kopia":   # kopia keeps the remote name inside its connection files
            for r_old, r_new in zip(restic_repos(j), restic_repos(upd)):
                a, b = kopia_config_path(j, r_old["repo"]), kopia_config_path(upd, r_new["repo"])
                try:
                    if r_old["repo"] != r_new["repo"] and a.exists():
                        t = rx.sub(new + ":", a.read_text())
                        b.parent.mkdir(parents=True, exist_ok=True)
                        b.write_text(t)
                        b.chmod(0o600)
                        if a != b:
                            a.unlink()
                except OSError as e:
                    report.append(f"⚠️ kopia job {j['name']}: couldn't update its connection file ({e})")
        state["backup_jobs"][i] = upd
        ok, msg = generate_engine_backup_files(upd, state)
        if (upd.get("check") or {}).get("enabled"):
            install_check(eng, upd, state)
        report.append(("✅ " if ok else "❌ ") + f"{eng} job {upd['name']}: script regenerated")
    # Backrest plans (root): only those that use this computer's rclone config
    # (each destination by its own config: a plan merged into another keeps the rclone config it had — a remote of the same
    # name in Backrest's own rclone.conf is another remote, and stays as it is)
    for i, j in enumerate(state.get("backrest_jobs", [])):
        def mine(d: dict) -> bool:
            return _uses_own_rclone_conf(d) or d.get("rclone_conf") in also_confs
        main = {k: v for k, v in j.items() if k != "merged_plans"}
        parts = [main] + list(j.get("merged_plans") or [])
        news = [job_with_remote("backrest", d, old, new, names) if mine(d) else d for d in parts]
        theirs = [d for d in parts if not mine(d) and job_with_remote("backrest", d, old, new, names) != d]
        upd = {**news[0], **({"merged_plans": news[1:]} if "merged_plans" in j else {})}
        for d in theirs:
            report.append(f"ℹ️ Backrest plan {d.get('name')}: uses its own rclone config ({d.get('rclone_conf')}) — "
                          "left as it is")
        if upd == j:
            continue
        if not root_ok:
            report.append(f"⚠️ Backrest plan {j['name']}: needs your sudo password — rename again from the app, "
                          "or Edit the plan and Save")
            continue
        state["backrest_jobs"][i] = upd
        ok, msg = install_br_job(upd, None)
        if (upd.get("check") or {}).get("enabled"):
            install_check("backrest", upd, state)
        report.append(("✅ " if ok else "❌ ") + f"Backrest plan {upd['name']}: {msg}")
    # scheduled config backups store the remote name on its own
    for j in state.get("cfgbak_jobs", []):
        hit = False
        for d in j.get("dests", []):
            if d.get("source", "").rstrip(":") == old:
                d["source"] = new + (":" if d["source"].endswith(":") else "")
                hit = True
        if hit:
            report.append(f"✅ config backup {j.get('name')}: destination updated")
    return report


# --- a mount point moved (fstab edit): carry every job that uses paths under it along ---
def path_mover(state: dict, old: str, new: str):
    """A function that gives back the same settings (a job, a list, a text) with the local folder old, and everything below it, now
    at new. A value that's a path is one path, spaces and all ("/media/Backup 2" isn't in "/media/Backup"); only in commands and
    option text does a space end one — there a name that's known to go on is left alone too."""
    old, new = old.rstrip("/"), new.rstrip("/")
    if not old:
        return lambda o: o
    # (not '/old2', not 'host:/old': that one is on another computer; '/old:/data' — a compose volume, its folder here — is)
    rx = re.compile(r"(?<![\w.:/-])" + re.escape(old) + r"(?=/|$|[\s\"',;:\]\)])")
    longer: set[str] = set()      # (folders beside it called the same and then a space: "/media/Backup 2")

    def gather(o) -> None:
        if isinstance(o, str):
            o = o.removeprefix("local:")
            if o.startswith(old + " "):
                longer.add(old + o[len(old):].split("/")[0].split("\n")[0])
        elif isinstance(o, dict):
            for k, v in o.items():
                if not free_text(k):
                    gather(v)
        elif isinstance(o, (list, tuple)):
            for v in o:
                gather(v)

    def free_text(key) -> bool:
        return str(key).endswith(("flags", "command", "cmd", "extra_args", "sleep_after"))      # (sleep_after: what a wake step runs at the end)

    def loose(s: str) -> str:
        return rx.sub(lambda m: m.group(0) if any(s.startswith(x, m.start()) and s[m.start() + len(x):m.start() + len(x) + 1]
                                                  in ("", "/", '"', "'", ",", ";", ":", ")", "]", " ", "\n") for x in longer) else new, s)

    def whole(s: str) -> str:
        head = "local:" if s.startswith("local:") else ""
        p = s[len(head):]
        if not p.startswith("/"):
            return loose(s)
        return head + new + p[len(old):] if p == old or p.startswith(old + "/") else s

    def walk(o, key=""):
        if isinstance(o, str):
            if free_text(key):
                return loose(o)
            if key in ("excludes", "iexcludes", "exclude", "files"):      # (several in one text)
                sep = "\n" if "\n" in o else ","
                return sep.join(x[:len(x) - len(x.lstrip())] + whole(x.lstrip()) for x in o.split(sep))
            return whole(o)
        if isinstance(o, list):
            return [walk(x, key) for x in o]
        if not isinstance(o, dict):
            return o
        upd = {k: walk(v, k) for k, v in o.items()}
        if isinstance(o.get("dest"), str) and "source" in o:      # (a sync's places joined: each on its own)
            was = sync_dests(o)
            now = [whole(d) for d in was]
            upd["dest"] = ",".join(now) if now != was else o["dest"]
        return upd
    gather(state)
    try:
        longer.update(old + n[len(os.path.basename(old)):] for n in os.listdir(os.path.dirname(old) or "/")
                      if n.startswith(os.path.basename(old) + " "))
    except OSError:
        pass
    walk.text = loose      # type: ignore[attr-defined] — (a whole file's text: a compose file, Kopia's connection)
    return walk


def path_users(state: dict, old: str) -> list[str]:
    """What refers to the folder 'old' (or below it): mounts, sync / backup jobs, schedules, stacks, shares."""
    move = path_mover(state, old, old + "\n")      # (no path ends like that: changed = it's used)
    uses = lambda j: move(j) != j  # noqa: E731
    out = []
    names = {"mounts": "rclone mount", "syncs": "sync job", "restic_jobs": "Restic job", "backup_jobs": None,
             "backrest_jobs": "Backrest plan", "cfgbak_jobs": "config backup schedule",
             "pbs_jobs": "Proxmox Backup job", "snapshot_jobs": "snapshot schedule", "smb_shares": "SMB share", "nfs_exports": "NFS export"}
    for key, word in names.items():
        for j in state.get(key, []):
            if uses(j):
                out.append(f"{word or (j.get('engine', 'borg').capitalize() + ' job')} "
                           f"{j.get('label') or j.get('name') or j.get('id') or j.get('path')}")
    out += [f"replication {j.get('name')}" for j in state.get("replications", []) if uses(str(j.get("source") or ""))]
    # (its source only: the target is a folder on the other computer)
    for eng, stacks in (state.get("compose_stacks") or {}).items():
        for n, st in stacks.items():
            if uses(st):
                out.append(f"{eng} compose stack {n}")
    return out


def move_path_everywhere(state: dict, old: str, new: str, root_ok: bool) -> list[str]:
    """Rewrite every job's settings and scripts from old/… to new/… (a mount point moved)."""
    move = path_mover(state, old, new)
    report: list[str] = []

    def changed(item: dict) -> tuple[dict, bool]:
        upd = move(item)
        return upd, upd != item

    for i, m in enumerate(state.get("mounts", [])):
        m = mount_with_own_flags(m)
        upd, ch = changed(m)
        if ch:
            rewrite_mount(state, i, upd, f"{old} is {new} now", report)
    for i, j in enumerate(state.get("syncs", [])):
        upd, ch = changed(j)
        if not ch:
            continue
        if upd.get("trigger") == "cron-root" and not root_ok:
            report.append(f"⚠️ sync {j.get('label') or j['id']}: runs as root — open its Edit form and Save once")
        state["syncs"][i] = upd
        ok, msg = apply_sync_job(state, upd, j)
        report.append(("✅ " if ok else "❌ ") + f"sync {upd.get('label') or upd['id']}: {msg}")
    for i, j in enumerate(state.get("restic_jobs", [])):
        upd, ch = changed(j)
        if not ch:
            continue
        state["restic_jobs"][i] = upd
        ok, _m = generate_restic_backup_files(upd, state)
        if (upd.get("check") or {}).get("enabled"):
            install_check("restic", upd, state)
        report.append(("✅ " if ok else "❌ ") + f"Restic job {upd['name']}: script regenerated")
    for i, j in enumerate(state.get("backup_jobs", [])):
        upd, ch = changed(j)
        if not ch:
            continue
        eng = j.get("engine", "borg")
        if eng == "kopia":     # kopia's connection file is named after the repository path
            for r_old, r_new in zip(restic_repos(j), restic_repos(upd)):
                a, b = kopia_config_path(j, r_old["repo"]), kopia_config_path(upd, r_new["repo"])
                try:
                    if a.exists() and a != b:
                        put_file(b, move.text(a.read_text()))      # (on the disk before the old one goes)
                        a.unlink()
                except OSError as e:
                    report.append(f"⚠️ kopia job {j['name']}: couldn't move its connection file ({e})")
        state["backup_jobs"][i] = upd
        ok, _m = generate_engine_backup_files(upd, state)
        if (upd.get("check") or {}).get("enabled"):
            install_check(eng, upd, state)
        report.append(("✅ " if ok else "❌ ") + f"{eng} job {upd['name']}: script regenerated")
    for i, j in enumerate(state.get("backrest_jobs", [])):
        upd, ch = changed(j)
        if not ch:
            continue
        if not root_ok:
            report.append(f"⚠️ Backrest plan {j['name']}: needs sudo — Edit the plan and Save once")
            continue
        state["backrest_jobs"][i] = upd
        ok, msg = install_br_job(upd, None)
        if (upd.get("check") or {}).get("enabled"):
            install_check("backrest", upd, state)
        report.append(("✅ " if ok else "❌ ") + f"Backrest plan {upd['name']}: {msg}")
    for i, j in enumerate(state.get("cfgbak_jobs", [])):
        upd, ch = changed(j)
        if ch:
            state["cfgbak_jobs"][i] = upd
            report.append(f"✅ config backup schedule {j.get('name')}: destination updated")
    if state.get("cfgbak_places"):
        state["cfgbak_places"] = move(state["cfgbak_places"])
    for i, j in enumerate(state.get("snapshot_jobs", [])):
        upd, ch = changed(j)
        if not ch:
            continue
        ok, msg = generate_snapshot_job(upd) if root_ok else (False, "needs sudo")
        if ok:
            state["snapshot_jobs"][i] = upd
            report.append(f"✅ snapshot schedule {j.get('name')}: now of {upd.get('target')}")
        else:
            report.append(f"⚠️ snapshot schedule {j.get('name')}: still uses {old} ({msg}) — remove it and make it again "
                          "for the new folder (its old snapshots stay)")
    for i, j in enumerate(state.get("pbs_jobs", [])):
        upd, ch = changed(j)
        if not ch:
            continue
        state["pbs_jobs"][i] = upd
        ok, msg = install_pbs_job(upd)
        report.append(("✅ " if ok else "❌ ") + f"Proxmox Backup job {upd.get('name')}: {msg}")
    for j in state.get("replications", []):
        src = str(j.get("source") or "")
        if move(src) != src:
            report.append(f"⚠️ replication {j.get('name')}: it copies {j.get('source')} — remove it and make it again for the "
                          "new folder (🏠 Own Servers & Replication); what was sent stays there")
    for eng, stacks in (state.get("compose_stacks") or {}).items():
        for n, st in list(stacks.items()):
            upd, ch = changed(st)
            if ch:
                stacks[n] = upd
                report.append(f"✅ {eng} compose stack {n}: folder updated — its running containers still use the "
                              "old paths until you ▶ Up the stack (Docker page)")
    for eng, stacks in (state.get("compose_stacks") or {}).items():   # paths written inside compose files
        for n, st in stacks.items():
            for f in [x for x in (st.get("files") or "").split(",") if x] + \
                    ([os.path.join(st["dir"], ".env")] if st.get("dir") else []):
                try:
                    txt = Path(f).read_text(errors="replace")
                    if move.text(txt) != txt:
                        report.append(f"⚠️ {eng} stack {n}: {os.path.basename(f)} mentions {old} — change it in "
                                      "📝 Edit compose & .env (the editor's checks flag paths that don't exist)")
                except OSError:
                    pass
    for key, word in (("smb_shares", "SMB share"), ("nfs_exports", "NFS export")):
        for j in state.get(key, []):
            if changed(j)[1]:
                report.append(f"⚠️ {word} {j.get('name') or j.get('path')}: shares a folder there — remove it and "
                              "share the new path (Samba / NFS keep their own config)")
    save_state(state)
    return report


