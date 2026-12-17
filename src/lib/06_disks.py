# =========================================================================================
# --- DISKS & DEVICES: stable device paths, boot/home protection, partitioning ---
# =========================================================================================
CRITICAL_MOUNTS: dict[str, str] = {
    "/": "the running system (/)", "/boot": "/boot (the boot loader and kernels)",
    "/boot/efi": "the EFI boot partition", "/efi": "the EFI boot partition", "/usr": "/usr (system programs)",
    "/var": "/var (system data)", "/home": "/home (users' files)",
}
# Folders that recursive chown/chmod, mirror syncs or mounts must not touch without an explicit override.
PROTECTED_DIRS = ("/etc", "/usr", "/bin", "/sbin", "/lib", "/lib32", "/lib64", "/libx32", "/boot", "/proc", "/sys",
                  "/dev", "/run", "/root")
PROTECTED_EXACT = ("/", "/var", "/var/lib", "/var/log", "/opt", "/srv", "/mnt", "/media", "/home", "/tmp")
MKFS_TYPES: list[tuple[str, str, str]] = [
    # (label, fstype, command)
    ("ext4 — Linux default, safe choice", "ext4", "mkfs.ext4"),
    ("xfs — large files, Red Hat default", "xfs", "mkfs.xfs"),
    ("btrfs — snapshots, compression", "btrfs", "mkfs.btrfs"),
    ("exFAT — USB sticks shared with Windows / macOS", "exfat", "mkfs.exfat"),
    ("FAT32 (vfat) — EFI partitions, old devices", "vfat", "mkfs.vfat"),
    ("NTFS — Windows disks", "ntfs", "mkfs.ntfs"),
]


def _device_links() -> dict[str, list[str]]:
    """real device path → its /dev/zvol/…, /dev/disk/by-id/… names — and, for a disk without a serial number (most
    virtual disks), its /dev/disk/by-partuuid/… (partitions) or /dev/disk/by-path/… (the port / slot) names."""
    out: dict[str, list[str]] = {}
    roots = [Path("/dev/zvol"), Path("/dev/disk/by-id"), Path("/dev/disk/by-partuuid"), Path("/dev/disk/by-path")]
    for root in roots:
        if not root.is_dir():
            continue
        for dirpath, _dirs, files in os.walk(root):
            for f in files + _dirs:
                link = Path(dirpath) / f
                if not link.is_symlink():
                    continue
                try:
                    real = str(link.resolve())
                except OSError:
                    continue
                out.setdefault(real, []).append(str(link))
    return out


def _link_rank(link: str) -> tuple:
    """Lower = nicer: zvol names, then LVM names, then model+serial ids, then WWN/EUI ids."""
    name = link.rsplit("/", 1)[-1]
    if link.startswith("/dev/zvol/"):
        return (0, len(link))
    if link.startswith("/dev/disk/by-partuuid/"):
        return (6, len(name))               # (only when there's no by-id name: a partition's own id)
    if link.startswith("/dev/disk/by-path/"):
        return (7, len(name))               # (last: it stays the same unless the disk moves to another port / slot)
    if name.startswith("dm-name-"):
        return (1, len(name))
    if name.startswith(("dm-uuid-", "lvm-pv-uuid-", "md-uuid-")):
        return (5, len(name))
    if name.startswith(("wwn-", "nvme-eui.", "nvme-nvme.")) or "eui." in name:
        return (4, len(name))
    return (2, len(name))


def stable_device_path(kpath: str, links: dict[str, list[str]] | None = None,
                       by_path: bool = True) -> tuple[str, str]:
    """The name to use in fstab and commands: /dev/zvol/<pool>/<vol> for zvols, /dev/disk/by-id/… for
    everything else. These don't change when disks are added or reordered (sda / vdb can). Returns
    (path, kind) with kind 'zvol', 'by-id', 'by-partuuid', 'by-path' (a disk without a serial number — most virtual
    disks: named by the port / slot it's on) or 'kernel' (nothing stable exists)."""
    links = links if links is not None else _device_links()
    # by_path=False: a USB / removable drive — its port name follows the port, not the drive
    cands = sorted((x for x in links.get(kpath, []) if by_path or not x.startswith("/dev/disk/by-path/")),
                   key=_link_rank)
    if cands:
        c = cands[0]
        return c, ("zvol" if c.startswith("/dev/zvol/") else "by-partuuid" if c.startswith("/dev/disk/by-partuuid/")
                   else "by-path" if c.startswith("/dev/disk/by-path/") else "by-id")
    return kpath, "kernel"


CRYPTTAB_PATH = Path("/etc/crypttab")


def device_family(d: dict, rows: list[dict]) -> list[dict]:
    """The device and everything on it, all the way down (partition → LUKS or LVM → volume)."""
    paths, out = {d["path"]}, [x for x in rows if x["path"] == d["path"]][:1] or [d]
    grew = True
    while grew:
        held = {p for x in out for p in x.get("logicals") or []}
        more = {x["path"]: x for x in rows if (x.get("parent") in paths or x["path"] in held) and x["path"] not in paths}
        paths |= set(more)
        out += more.values()
        grew = bool(more)
    return out


def mark_extended(rows: list[dict]) -> None:
    """An MBR disk's extended partition only holds the list of the logical ones (sda5, sda6…): lsblk shows it as an empty 1 KB
    partition and hangs them under the disk, yet they all go with it. Marked here: "extended", and "logicals" = those."""
    for d in rows:
        if d.get("type") != "part":
            continue
        mates = [(x["path"], partition_number(x["path"])) for x in rows if x.get("type") == "part" and x["path"] != d["path"]
                 and x.get("parent") in (d.get("parent"), d["path"])]
        kind = d.get("parttype") or ""
        if kind:
            ext = bool(re.fullmatch(r"0x0*(5|f|85)", kind.lower()))
        else:      # (no type known: the kernel gives an extended one a size of 1 KB, 4 KB on a disk with 4K blocks)
            ext = 0 < int(d.get("size") or 0) <= 4096 and (partition_number(d["path"]) or 9) <= 4 and any((n or 0) >= 5 for _p, n in mates)
        if ext:
            # (one whose number isn't known counts as inside: better named once too often)
            d["extended"], d["logicals"] = True, [p for p, n in mates if n is None or n >= 5]


def extended_text(d: dict) -> str:
    """'extended (holds sda5, sda6)' — in place of "no filesystem"; "" for anything else."""
    if not d.get("extended"):
        return ""
    return f"extended (holds {', '.join(os.path.basename(p) for p in d['logicals']) or 'no partitions'})"


def device_busy(d: dict, rows: list[dict]) -> bool:
    """Mounted, or a disk / extended partition with a mounted partition."""
    return bool(d["mounts"]) or any(x["mounts"] for x in rows if x.get("parent") == d["path"] or x["path"] in (d.get("logicals") or []))


def spec_is_device(spec: str, x: dict) -> bool:
    """Does this name from fstab or crypttab (UUID=…, LABEL=…, a path) mean the device x?"""
    key, _, val = spec.partition("=")
    val = val.strip('"')
    return bool(key == "UUID" and val and val.lower() == (x.get("uuid") or "").lower() or
                key == "LABEL" and val and val == x.get("label") or
                key in ("PARTUUID", "PARTLABEL") and os.path.realpath(f"/dev/disk/by-{key.lower()}/{val}") == x["path"] or
                spec.startswith("/dev/") and os.path.realpath(spec) in (x["path"], os.path.realpath(x.get("stable") or "/-")))


def crypttab_lines_of(d: dict, rows: list[dict]) -> tuple[list[dict], bool]:
    """(the /etc/crypttab lines that unlock this device or something on it: {name, line, dev, dev_uuid}; False when the file is
    there but you may not read it)."""
    try:
        text = CRYPTTAB_PATH.read_text(errors="surrogateescape")
    except FileNotFoundError:
        return [], True
    except OSError:
        return [], False
    out = []
    for line in text.splitlines():
        f = line.split()
        if len(f) < 2 or f[0].startswith("#"):
            continue
        x = next((x for x in device_family(d, rows) if spec_is_device(fstab_unescape(f[1]), x)), None)
        if x:
            out.append({"name": fstab_unescape(f[0]), "line": " ".join(f), "dev": x["path"], "dev_uuid": x.get("uuid") or ""})
    return out, True


def crypttab_note(d: dict, rows: list[dict]) -> str:
    """What to say about /etc/crypttab before this device is erased ("" = nothing)."""
    lines, readable = crypttab_lines_of(d, rows)
    if lines:
        return ("/etc/crypttab unlocks this at every start:\n" + "\n".join("  " + shown_text(x["line"]) for x in lines) +
                "\nOnce it's erased, the next start waits for a disk that isn't there any more. Take that line out by hand "
                "afterwards: sudo nano /etc/crypttab")
    if not readable and any(x.get("fstype") == "crypto_LUKS" for x in device_family(d, rows)):
        return ("This holds an encrypted volume, and /etc/crypttab can't be read without sudo. Look there afterwards (sudo cat "
                "/etc/crypttab): a line for it makes the next start wait for it.")
    return ""


def fstab_lines_of(d: dict, rows: list[dict]) -> list[dict]:
    """The fstab lines (switched on) that mount this device or anything on it, however they name it — also a locked volume that
    /etc/crypttab opens at start. Each also says which device that is, and its UUID now."""
    devs = device_family(d, rows)
    locked = {os.path.join("/dev/mapper", c["name"]): c for c in crypttab_lines_of(d, rows)[0]}
    try:
        entries = [e for e in parse_fstab(read_fstab() or "") if not e["disabled"]]
    except OSError:
        return []
    out = []
    for e in entries:
        x = next((x for x in devs if spec_is_device(e["spec"], x)), None)
        if x:
            out.append({**e, "dev": x["path"], "dev_uuid": x.get("uuid") or ""})
        elif e["spec"] in locked:
            out.append({**e, "dev": locked[e["spec"]]["dev"], "dev_uuid": locked[e["spec"]]["dev_uuid"]})
    return out


def list_block_devices() -> tuple[list[dict], str]:
    """Every disk, partition, LVM volume, RAID and zvol, flattened with depth (children follow their parent)."""
    if not shutil.which("lsblk"):
        return [], "lsblk is not installed (util-linux)."
    rc, out = _run_quiet(["lsblk", "-J", "-b", "-p", "-o",
                          "NAME,KNAME,SIZE,TYPE,FSTYPE,LABEL,UUID,MOUNTPOINT,MODEL,SERIAL,PKNAME,RM,RO,TRAN,PARTTYPE"],
                         timeout=30)
    if rc != 0:
        return [], out.strip() or "lsblk failed"
    try:
        data = json.loads(out)
    except ValueError:
        return [], "Couldn't read lsblk's output."
    links = _device_links()
    mounts: dict[str, list[str]] = {}
    try:
        for line in Path("/proc/self/mounts").read_text(errors="surrogateescape").splitlines():
            f = line.split()
            if len(f) >= 2 and f[0].startswith("/dev/"):
                try:
                    real = str(Path(f[0]).resolve())
                except OSError:
                    real = f[0]
                mounts.setdefault(real, []).append(fstab_unescape(f[1]))
    except OSError:
        pass
    swaps = set()
    try:
        for line in Path("/proc/swaps").read_text().splitlines()[1:]:
            if line.split():
                swaps.add(str(Path(line.split()[0]).resolve()))
    except OSError:
        pass
    flat: list[dict] = []
    seen: set[str] = set()

    def walk(nodes: list[dict], depth: int, parent: str, portable: bool = False) -> None:
        for n in nodes or []:
            kname = n.get("kname") or n.get("name") or ""
            key = f"{kname}|{parent}"
            if key in seen:
                continue
            seen.add(key)
            mps = list(dict.fromkeys(([n["mountpoint"]] if n.get("mountpoint") else []) + mounts.get(kname, [])))
            if kname in swaps and "[SWAP]" not in mps:
                mps.append("[SWAP]")
            dtype = n.get("type") or ""
            portable = portable or (n.get("tran") or "") == "usb" or bool(n.get("rm"))
            stable, kind = stable_device_path(kname, links, by_path=not portable)
            if kname.startswith("/dev/zd"):
                dtype = "zvol" if dtype == "disk" else dtype
            flat.append({
                "path": kname, "name": n.get("name") or kname, "size": int(n.get("size") or 0), "type": dtype,
                "fstype": n.get("fstype") or "", "label": n.get("label") or "", "uuid": n.get("uuid") or "",
                "mounts": mps, "model": (n.get("model") or "").strip(), "serial": (n.get("serial") or "").strip(),
                "parent": parent, "removable": bool(n.get("rm")), "ro": bool(n.get("ro")),
                "tran": n.get("tran") or "", "depth": depth, "stable": stable, "stable_kind": kind,
                "seq": disk_seq(kname) or disk_seq(parent),
                "children": [c.get("kname") or c.get("name") for c in n.get("children") or []],
                "parttype": n.get("parttype") or "",
            })
            walk(n.get("children") or [], depth + 1, kname, portable)

    walk(data.get("blockdevices") or [], 0, "")
    # zram / loop / rom devices are never what you want to partition or mount here
    flat = [d for d in flat if not d["path"].startswith(("/dev/zram", "/dev/loop", "/dev/sr", "/dev/ram"))]
    mark_extended(flat)
    return flat, ""


def _ancestors(kpath: str) -> list[str]:
    """kpath and every device under it (partition → disk, LV → PV → disk, md → members), via lsblk -s."""
    rc, out = _run_quiet(["lsblk", "-s", "-l", "-n", "-p", "-o", "KNAME", kpath], timeout=15)
    if rc != 0:
        return [kpath]
    return list(dict.fromkeys([kpath] + [l.strip() for l in out.splitlines() if l.strip()]))


def protected_devices() -> dict[str, str]:
    """Devices holding the system, boot files, /home, your home folder or swap → why. Includes the disks
    under them (partitioning a disk destroys every partition on it)."""
    out: dict[str, str] = {}
    targets = dict(CRITICAL_MOUNTS)
    targets[str(HOME)] = f"your home folder ({HOME})"
    srcs: list[tuple[str, str, str]] = []
    for mp, why in targets.items():
        args = ["findmnt", "-n", "-o", "SOURCE,FSTYPE"]
        args += ["-T", mp] if mp == str(HOME) else ["--mountpoint", mp]
        rc, o = _run_quiet(args, timeout=10)
        if rc == 0 and o.strip():
            # (mounted "on first access": systemd's own line comes first, the real mount last)
            f = o.strip().splitlines()[-1].split()
            srcs.append((re.sub(r"\[.*\]$", "", f[0]), f[1] if len(f) > 1 else "", why))
    try:
        for line in Path("/proc/swaps").read_text().splitlines()[1:]:
            if line.split() and line.split()[0].startswith("/dev/"):
                srcs.append((line.split()[0], "swap", "swap space in use"))
    except OSError:
        pass
    for src, fstype, why in srcs:
        devs: list[str] = []
        if fstype == "zfs" and shutil.which("zpool"):
            pool = src.split("/")[0]
            rc, o = _run_quiet(["zpool", "status", "-P", pool], timeout=15)
            for tok in o.split():
                if tok.startswith("/dev/"):
                    devs.append(tok)
        elif src.startswith("/dev/"):
            devs.append(src)
        for d in devs:
            try:
                real = str(Path(d).resolve())
            except OSError:
                real = d
            for a in _ancestors(real):
                out.setdefault(a, why)
    # (a virtual machine's disk — a zvol or a whole drive given to it: nothing on this computer shows it's in use)
    with contextlib.suppress(Exception):
        for vm in vm_inventory():
            for vd in vm.get("disks", []):
                if str(vd.get("path", "")).startswith("/dev/"):
                    for a in _ancestors(os.path.realpath(vd["path"])):
                        out.setdefault(a, f"a disk of the virtual machine '{vm['name']}'")
    # (an extended partition goes with what's in it: lsblk doesn't name it above its logical partitions)
    for x in list_block_devices()[0] if out else []:
        hit = next((p for p in x.get("logicals") or [] if p in out), None)
        if hit:
            out.setdefault(x["path"], f"{out[hit]}, on {os.path.basename(hit)} inside it")
    return out


def is_usb_drive(d: dict) -> bool:
    """A whole drive connected over USB (sticks, card readers, USB disks) — the only targets for bootable images."""
    return d.get("type") == "disk" and (d.get("tran") or "").lower() == "usb"


_POOLS = {"at": 0.0, "names": set()}


def imported_zfs_pools() -> set[str]:
    """Names of the ZFS pools in use on this computer (cached a few seconds; empty without ZFS)."""
    if time.time() - _POOLS["at"] > 10:
        rc, out = _run_quiet(["zpool", "list", "-H", "-o", "name"], timeout=10) if shutil.which("zpool") else (1, "")
        names = set(out.split()) if rc == 0 else set()
        with contextlib.suppress(OSError):   # (also without zpool's rights: the kernel lists imported pools)
            names |= {p.name for p in Path("/proc/spl/kstat/zfs").iterdir() if p.is_dir()}
        _POOLS.update(at=time.time(), names=names)
    return _POOLS["names"]


def member_guard(dev: dict, family: list[str], by_path: dict) -> tuple[str | None, str | None]:
    """(hard block, overridable warning) for a device that's part of something bigger: a disk of a ZFS pool in
    use is never erased (it would break that pool); one of a pool not imported here, software RAID, LVM or an
    encrypted volume needs the override."""
    for k in family:   # (first the whole family: a pool in use behind LUKS / next to RAID still blocks)
        x = by_path.get(k) or {}
        label = x.get("label") or ""
        if x.get("fstype") == "zfs_member" and label and label in imported_zfs_pools():
            return (f"{k} is a disk of the ZFS pool '{label}', which is in use. Erasing it would break that "
                    "pool — take it out of the pool first (zpool detach / replace)."), None
    for k in family:
        x = by_path.get(k) or {}
        fs, label = x.get("fstype") or "", x.get("label") or ""
        if fs == "zfs_member":
            return None, f"{k} was part of a ZFS pool{' (' + label + ')' if label else ''} that isn't imported here"
        if fs == "linux_raid_member":
            return None, f"{k} is part of a software RAID (mdraid){' ' + label if label else ''}"
        if fs == "LVM2_member":
            return None, f"{k} is an LVM physical volume"
        if fs == "crypto_LUKS" and x.get("children"):
            return None, f"{k} is an encrypted (LUKS) volume that is open right now"
    return None, None


def disk_target(d: dict) -> str:
    """The name to write to: the drive's own (by-id) name when it has one — /dev/sdX is only the slot it's in, and a
    different drive plugged in meanwhile takes it."""
    st = str(d.get("stable") or "")
    # (only a name from the hardware: one from what's ON it — an LVM or RAID label — is gone once wipefs ran)
    content = ("lvm-pv-uuid-", "md-uuid-", "md-name-", "dm-uuid-", "dm-name-")
    if st.startswith("/dev/disk/by-id/") and not st[len("/dev/disk/by-id/"):].startswith(content):
        return st
    return d["path"]


def partition_number(path: str) -> int | None:
    """Which number a partition has on its disk, as the kernel says it — not the digits its name ends with: on a
    multipath or fake-RAID disk /dev/dm-2 can be partition 1, and partition 2 was deleted instead. None: not known."""
    name = os.path.basename(os.path.realpath(path))
    base = Path("/sys/class/block") / name
    try:
        return int((base / "partition").read_text())
    except (OSError, ValueError):
        pass
    try:
        m = re.match(r"part(\d+)-", (base / "dm" / "uuid").read_text())
        return int(m.group(1)) if m else None
    except OSError:
        pass
    m = re.fullmatch(r"(?:[shv]d[a-z]+|xvd[a-z]+|(?:nvme\d+n|mmcblk|loop|zd|md)\d+p)(\d+)", name)
    return int(m.group(1)) if m else None


def disk_seq(dev: str) -> str:
    """The number Linux gives a disk each time it's plugged in (5.15+): tells two identical sticks apart. "" = unknown."""
    try:
        return (Path("/sys/class/block") / dev.rsplit("/", 1)[-1] / "diskseq").read_text().strip() if dev else ""
    except OSError:
        return ""


def same_disk_guard(d: dict) -> list[list[str]]:
    """A first step before anything destructive: the drive's own name must still lead to the same /dev/sdX — after a
    SHA-256 check that took minutes, or a drive swapped while the form was open, nothing is written."""
    st = str(d.get("stable") or "")
    q = shlex.quote
    seq = []
    if d.get("seq"):      # (no name of its own, or one it shares with another stick: was it plugged in again since?)
        disk = (d["path"] if disk_seq(d["path"]) else d.get("parent") or d["path"]).rsplit("/", 1)[-1]
        gone = f"❌ {d['path']} was unplugged or swapped - nothing was written."
        seq = [["sh", "-c", f'[ "$(cat /sys/class/block/{q(disk)}/diskseq 2>/dev/null)" = {q(d["seq"])} ] || {{ echo {q(gone)}; exit 1; }}']]
    if not st.startswith("/dev/disk/"):
        return seq
    msg = f"❌ {st} is no longer {d['path']} (the drive was unplugged or swapped) - nothing was written."
    return [["sh", "-c", f'[ "$(readlink -f {q(st)})" = {q(d["path"])} ] || {{ echo {q(msg)}; exit 1; }}'], *seq]


def wipe_all_steps(target, fresh: bool = False) -> list[list[str]]:
    """target: the drive / partition as listed (a dict) — its same-drive check comes first, always (review of
    2026-12-15: a check added to each tool on its own was missed by the next one). A plain device path only with
    fresh=True: a partition made earlier in the same steps."""
    if isinstance(target, dict):
        return [*same_disk_guard(target), *_wipe_all_steps(target["path"])]
    if not fresh:
        raise TypeError("wipe_all_steps needs the disk as listed (for its same-drive check), or fresh=True")
    return _wipe_all_steps(target)


def _wipe_all_steps(dev: str) -> list[list[str]]:
    """Erase the old signatures of a disk AND of the partitions on it (inside them first): wiping only the disk leaves
    old pool / file system / LUKS records inside the partitions — a new partition at the same place brings the old
    pool or file system back (it shows up again to import, or as "two kinds of file system")."""
    rc, out = _run_quiet(["lsblk", "-nrpo", "NAME,TYPE", dev], timeout=15)
    parts = [ln.split()[0] for ln in out.splitlines() if rc == 0 and len(ln.split()) == 2 and ln.split()[1] == "part"
             and ln.split()[0] != dev]
    return [["sudo", "wipefs", "-a", x] for x in parts[::-1]] + [["sudo", "wipefs", "-a", dev]]


def device_guard(dev: dict, devices: list[dict], protected: dict[str, str], delete: bool = False) -> tuple[str | None, str | None]:
    """(hard block, overridable warning) for a destructive action on dev: a mounted device (or one with a
    mounted partition) can't be changed at all; one holding the system or a home folder needs an override.
    delete: its entry in the partition table goes — the only thing that can be done to an extended partition."""
    by_path = {d["path"]: d for d in devices}
    if dev.get("extended") and not delete:
        names = ", ".join(os.path.basename(p) for p in dev["logicals"])
        return (f"{dev['path']} is an extended partition: it holds no files, only the list of the partitions inside it"
                f"{f' ({names})' if names else ''}. Written over, all of those would be gone. Pick "
                + ("one of those instead, or " if names else "") + "🗑 Delete Partition for the extended one"
                + (" with everything in it." if names else ".")), None
    family = [dev["path"]]
    i = 0
    while i < len(family):
        x = by_path.get(family[i]) or {}
        for c in [*x.get("children", []), *(x.get("logicals") or [])]:
            if c not in family:
                family.append(c)
        i += 1
    block, _w = member_guard(dev, family, by_path)
    if block:
        return block, None
    if dev.get("extended"):      # (one inside it that's mounted: no override — the partition table can't change under it)
        protected = {k: w for k, w in protected.items() if not any((by_path.get(f) or {}).get("mounts") for f in family)}
    for k in family:
        why = protected.get(k)
        if why:
            return None, (f"{dev['stable']} holds {why}" if k == dev["path"] else
                          f"{dev['stable']} contains {k}, which holds {why}")
    for k in family:
        mps = [m for m in (by_path.get(k) or {}).get("mounts", []) if m]
        if mps:
            how = ("That's the running system: it can only be done from another one, a rescue USB for example." if "/" in mps else
                   f"Turn the swap off first (sudo swapoff {k}), and switch off its line in /etc/fstab." if mps == ["[SWAP]"] else
                   "Unmount it first (fstab page → ⏏ Unmount).")
            return f"{k} is in use ({', '.join(mps)}). {how}", None
    # one filesystem over several disks (Btrfs RAID): only one of them shows as mounted, the others are just as busy
    for k in family:
        d = by_path.get(k) or {}
        if d.get("uuid") and d.get("fstype") == "btrfs":   # (not a cloned disk or two sticks from one ISO: same id, apart)
            twin = next((x for x in devices if x["path"] != k and x.get("uuid") == d["uuid"]
                         and x.get("fstype") == "btrfs" and x.get("mounts")), None)
            sysd = Path("/sys/fs/btrfs") / d["uuid"] / "devices"
            if twin and sysd.is_dir() and not (sysd / os.path.basename(os.path.realpath(k))).exists():
                twin = None              # (the kernel says it isn't one of that mounted filesystem's disks)
            if twin:
                return (f"{k} is part of the {d['fstype']} filesystem mounted at {', '.join(twin['mounts'])} (with "
                        f"{twin['path']}). Unmount it first (fstab page → ⏏ Unmount).", None)
    return member_guard(dev, family, by_path)


def path_guard(path: str) -> str | None:
    """Why a folder is dangerous to chown/chmod recursively, mirror into or mount over (None = fine)."""
    try:
        p = os.path.realpath(os.path.expanduser(path))
    except OSError:
        p = path
    home = os.path.realpath(str(HOME))
    if p == "/":
        return "it's the whole system (/)"
    if p == home:
        return f"it's your home folder ({home})"
    if home.startswith(p.rstrip("/") + "/"):
        return f"it contains your home folder ({home})"
    if p in PROTECTED_EXACT:
        return f"{p} is a system folder"
    for d in PROTECTED_DIRS:
        if p == d or p.startswith(d + "/"):
            return f"{p} is part of the operating system ({d})"
    for sub in (".ssh", ".gnupg", ".config", ".local"):
        if p == os.path.join(home, sub):
            return f"{p} holds your keys / settings"
    return None


def mkfs_command(fstype: str, dev: str, label: str = "") -> list[str]:
    tool = next((c for _, t, c in MKFS_TYPES if t == fstype), f"mkfs.{fstype}")
    cmd = [tool]
    if fstype in ("ext4", "ext3", "ext2"):
        cmd += ["-F"] + (["-L", label[:16]] if label else [])
    elif fstype in ("xfs", "btrfs"):
        cmd += ["-f"] + (["-L", label.encode()[:12 if fstype == "xfs" else 255].decode(errors="ignore")] if label else [])
    elif fstype == "vfat":
        cmd += ["-F", "32"] + (["-n", lab] if (lab := re.sub(r"[^A-Za-z0-9 _-]", "", label)[:11].strip().upper()) else [])
    elif fstype == "exfat":
        cmd += (["-L", label[:11]] if label else [])
    elif fstype == "ntfs":
        cmd += ["-f", "-F"] + (["-L", label[:32]] if label else [])      # (-F: a whole disk, without partitions)
    return cmd + [dev]


def default_mount_options(fstype: str) -> str:
    base = "defaults,nofail"
    if fstype == "btrfs":
        return base + ",compress=zstd:1"
    if fstype in ("vfat", "exfat", "ntfs", "ntfs3"):
        return f"{base},uid={os.getuid()},gid={os.getgid()},umask=022"
    return base


def wait_for_device(path: str, timeout: float = 15) -> bool:
    if shutil.which("udevadm"):
        _run_quiet(["sudo", "-n", "udevadm", "settle", "-t", str(int(timeout))], timeout=timeout + 5)
    end = time.time() + timeout
    while time.time() < end:
        if Path(path).exists():
            return True
        time.sleep(0.5)
    return Path(path).exists()


FS_DEP = {"ext4": "e2fsprogs", "xfs": "xfsprogs", "btrfs": "btrfs", "exfat": "exfatprogs", "vfat": "dosfstools",
          "ntfs": "ntfs"}
NOT_MOUNTABLE_FS = {"swap", "LVM2_member", "linux_raid_member", "crypto_LUKS", "zfs_member", "isw_raid_member",
                    "ddf_raid_member", "bcache"}

# (id, label, owner, group, dir mode, file mode). owner/group: "me", "keep", "web", "nobody", "nogroup", "ask".
PERM_PRESETS: list[tuple[str, str, str, str, str, str]] = [
    ("private", "🔒 Private — only me (folders 700, files 600)", "me", "me", "700", "600"),
    ("personal", "👀 Mine, everyone can read (755 / 644)", "me", "me", "755", "644"),
    ("group-rw", "👥 Team folder — the group can edit (2775 / 664, new files keep the group)", "me", "ask", "2775", "664"),
    ("group-ro", "👥 Group can read, only the owner edits (2750 / 640)", "me", "ask", "2750", "640"),
    ("web", "🌐 Website files — web server can read (group = web server, 2755 / 644)", "me", "web", "2755", "644"),
    ("web-rw", "🌐 Web uploads / cache — web server can write (2775 / 664)", "me", "web", "2775", "664"),
    ("guest", "🗂 Anonymous Samba / NFS share — anyone can read & write (nobody, 2777 / 666)", "nobody", "nogroup",
     "2777", "666"),
    ("dropbox", "📥 Drop folder — everyone can add files, only owners delete (1777, this folder only)", "keep", "keep",
     "1777", ""),
    ("readonly", "📚 Read-only archive — nobody can change it (555 / 444)", "keep", "keep", "555", "444"),
    ("scripts", "⚙️ Scripts folder — files executable (755 / 755)", "me", "me", "755", "755"),
    ("container", "🐳 Container / service data owned by another user (750 / 640)", "ask", "ask", "750", "640"),
    ("ssh", "🔑 Repair an SSH folder (~/.ssh 700, keys 600, *.pub 644)", "me", "me", "700", "600"),
    ("custom", "✏️ Custom owner, group and modes", "keep", "keep", "", ""),
]


def web_server_group() -> str:
    import grp
    for g in ("www-data", "apache", "http", "nginx", "wwwrun"):
        try:
            grp.getgrnam(g)
            return g
        except KeyError:
            continue
    return "www-data"


def nobody_group() -> str:
    import grp
    for g in ("nogroup", "nobody"):
        try:
            grp.getgrnam(g)
            return g
        except KeyError:
            continue
    return "nobody"


def perm_owner_problem(user: str, group: str) -> str | None:
    import grp
    import pwd
    if user and not user.isdecimal():
        try:
            pwd.getpwnam(user)
        except KeyError:
            return f"There's no user called '{user}' on this computer (a number like 1000 also works)."
    if group and not group.isdecimal():
        try:
            grp.getgrnam(group)
        except KeyError:
            return f"There's no group called '{group}' (create it first, or use a number)."
    return None


def perm_commands(path: str, user: str, group: str, dmode: str, fmode: str, recursive: bool,
                  ssh_fix: bool = False) -> list[list[str]]:
    """chown/chmod commands. Recursive work goes through find -xdev, so other filesystems mounted inside
    the folder are left alone, and symlinks are never followed."""
    cmds: list[list[str]] = []
    owner = f"{user}:{group}" if user and group else (user or (f":{group}" if group else ""))
    is_dir = os.path.isdir(path) and not os.path.islink(path)
    if ssh_fix:
        return [["chown", "-R", "-h", owner or f"{os.getuid()}:{os.getgid()}", path],
                ["chmod", "700", path],
                ["find", path, "-xdev", "-type", "d", "-exec", "chmod", "700", "{}", "+"],
                ["find", path, "-xdev", "-type", "f", "-exec", "chmod", "600", "{}", "+"],
                ["find", path, "-xdev", "-type", "f", "-name", "*.pub", "-exec", "chmod", "644", "{}", "+"]]
    if recursive and is_dir:
        if owner:
            cmds.append(["find", path, "-xdev", "-exec", "chown", "-h", owner, "{}", "+"])
        if dmode:
            cmds.append(["find", path, "-xdev", "-type", "d", "-exec", "chmod", dmode, "{}", "+"])
        if fmode:
            cmds.append(["find", path, "-xdev", "-type", "f", "-exec", "chmod", fmode, "{}", "+"])
    else:
        if owner:
            cmds.append(["chown", "-h", owner, path])
        mode = dmode if is_dir else fmode
        if mode:
            cmds.append(["chmod", mode, path])
    return cmds


def perm_survey(path: str, limit: int = 300000) -> dict:
    """How many files/folders a recursive change touches, and how many belong to someone else."""
    me = os.getuid()
    info = {"files": 0, "dirs": 0, "others": 0, "mounts": [], "truncated": False}
    try:
        top_dev = os.lstat(path).st_dev
    except OSError:
        return info
    for root, dirs, files in os.walk(path):
        keep = []
        for d in dirs:
            full = os.path.join(root, d)
            try:
                st = os.lstat(full)
            except OSError:
                continue
            if st.st_dev != top_dev:
                info["mounts"].append(full)
                continue
            info["dirs"] += 1
            info["others"] += st.st_uid != me
            keep.append(d)
        dirs[:] = keep
        for f in files:
            try:
                st = os.lstat(os.path.join(root, f))
            except OSError:
                continue
            info["files"] += 1
            info["others"] += st.st_uid != me
        if info["files"] + info["dirs"] > limit:
            info["truncated"] = True
            break
    return info


def describe_permissions(path: str, max_entries: int = 40) -> str:
    import grp
    import pwd
    import stat as _stat

    def who(st) -> str:
        try:
            u = pwd.getpwuid(st.st_uid).pw_name
        except KeyError:
            u = str(st.st_uid)
        try:
            g = grp.getgrgid(st.st_gid).gr_name
        except KeyError:
            g = str(st.st_gid)
        return f"{u}:{g}"

    try:
        st = os.lstat(path)
    except OSError as e:
        return f"{path}: {e.strerror or e}"
    lines = [f"{path}", f"  owner {who(st)}   mode {_stat.filemode(st.st_mode)} ({oct(st.st_mode & 0o7777)[2:]})"]
    guard = path_guard(path)
    if guard:
        lines.append(f"  🛡 Protected: {guard} — changes need an override.")
    if shutil.which("getfacl"):
        rc, out = _run_quiet(["getfacl", "-p", "-s", path], timeout=10)
        if rc == 0 and out.strip():
            lines.append("  ⚠️ This folder has ACLs (extra per-user rules), which can grant more than the mode shows:")
            lines += ["    " + l for l in out.strip().splitlines() if l and not l.startswith("#")]
    if _stat.S_ISDIR(st.st_mode):
        lines.append("")
        try:
            entries = sorted(os.scandir(path), key=lambda e: e.name)
        except OSError as e:
            lines.append(f"  (can't list: {e.strerror or e})")
            entries = []
        for e in entries[:max_entries]:
            try:
                est = e.stat(follow_symlinks=False)
            except OSError:
                continue
            lines.append(f"  {_stat.filemode(est.st_mode)}  {who(est):<22} {e.name}{'/' if e.is_dir() else ''}")
        if len(entries) > max_entries:
            lines.append(f"  … and {len(entries) - max_entries} more")
    return "\n".join(lines)


def sync_target_guard(loc: str) -> str | None:
    """Why mirroring into loc is dangerous (system folder, home folder or above), for local and SSH places."""
    if is_rclone_remote(loc):
        return None
    if is_ssh_location(loc):
        path = loc.split(":", 1)[1].rstrip("/") or "/"
        if path in ("/", "~", "", "/home", "/root", "/etc", "/usr", "/var", "/boot") or \
                re.match(r"^/home/[^/]+$", path):
            return "that's the system or a whole home folder on that host"
        return None
    return path_guard(loc)


