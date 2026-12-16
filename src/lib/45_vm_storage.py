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
