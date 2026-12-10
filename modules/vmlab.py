"""backupmanager module: vmlab — the practice lab and the recovery rehearsal (throw-away VMs)

BUILT by tools/build.py from the src/ pieces listed under "@module vmlab" in src/PARTS: edit those,
not this file. It runs inside backupmanager.py's own namespace, after its SHA-256 matched the one
that version of backupmanager.py expects; its page methods are added to BackupManagerApp."""
MODULE_KIND = "namespace"


# =========================================================================================
# --- 🧪 PRACTICE LAB: throw-away VMs to learn on (libvirt script + manual guide + exercises) ---
# =========================================================================================
LAB_DIR_DEFAULT = Path.home() / "backupmanager-lab"
LAB_NET = "192.168.123"
LAB_PASSWORD = "backuplab123"   # one simple password for the whole lab: the VMs are reachable only from your computer
LAB_VMS = [("main", 10, 3), ("nas", 11, 3), ("cloud", 12, 1)]    # name, last IP octet, extra data disks
LAB_DESKTOP = ("desktop", 13, 0)
LAB_APT_CACHE_PORT = 3142   # apt-cacher-ng on lab-cloud: every package is downloaded from the internet once                                   # optional: a graphical client computer
LAB_ALL_VMS = LAB_VMS + [LAB_DESKTOP]
LAB_DESKTOP_PACKAGES = ["xfce4", "xfce4-terminal", "lightdm", "lightdm-gtk-greeter", "thunar", "mousepad",
                        "gvfs-backends", "gvfs-fuse", "spice-vdagent", "rclone", "restic", "fuse3", "python3-venv",
                        "sqlite3", "tree"]
LAB_IMAGES = {
    "ubuntu": ("Ubuntu 24.04 LTS (has ZFS and Btrfs)", "https://cloud-images.ubuntu.com/noble/current/"
               "noble-server-cloudimg-amd64.img", "ubuntu24.04"),
    "debian": ("Debian 12 (Btrfs; ZFS needs the contrib repository)", "https://cloud.debian.org/images/cloud/"
               "bookworm/latest/debian-12-generic-amd64.qcow2", "debian12"),
}
LAB_PACKAGES = {
    # only what the first exercises need: Docker, Borg, Syncthing and Apprise are installed by the exercise that
    # uses them (backupmanager offers it on the page), so the lab is up much sooner
    "ubuntu": ["zfsutils-linux", "btrfs-progs", "rclone", "restic", "fuse3", "sshfs", "python3-venv", "sqlite3", "tree",
               "iptables"],   # iptables: the 💥 faults use it (tiny, usually there already)
    "debian": ["btrfs-progs", "rclone", "restic", "fuse3", "sshfs", "python3-venv", "sqlite3", "tree", "iptables"],
}


def lab_user_data(vm: str, distro: str, desktop: bool = False) -> str:
    """cloud-init for one lab VM. @@PUBKEY@@ and @@PW@@ are filled in by lab-up.sh (generated at build time)."""
    hosts = "\n".join(f"      {LAB_NET}.{ip} lab-{n}" for n, ip, _d in LAB_ALL_VMS)
    pk = {"cloud": ["curl", "ca-certificates", "apt-cacher-ng"], "desktop": LAB_DESKTOP_PACKAGES}.get(vm, LAB_PACKAGES[distro])
    cache = f"{LAB_NET}.{dict((n, ip) for n, ip, _d in LAB_ALL_VMS)['cloud']}:{LAB_APT_CACHE_PORT}"
    out = ["#cloud-config", f"hostname: lab-{vm}", "manage_etc_hosts: false", "users:", "  - name: lab",
           "    sudo: ALL=(ALL) NOPASSWD:ALL", "    shell: /bin/bash", "    lock_passwd: false",
           "    ssh_authorized_keys:", "      - @@PUBKEY@@",
           "ssh_pwauth: true    # lab only: so you can practise the first key setup with a password",
           "chpasswd:", "  expire: false", "  users:", "    - {name: lab, password: '@@PW@@', type: text}",
           "package_update: true", "packages:"] + [f"  - {p}" for p in pk] + [
           "write_files:", "  - path: /etc/hosts.lab", "    content: |", hosts,
           f"  - path: {LAB_PW_FILE}", "    permissions: '0644'", "    content: |", "      @@PW@@",
           f"  - path: {LAB_MARKER}", "    content: |", f"      lab-{vm}{' desktop=1' if desktop else ''}   "
           "# marks this VM as a practice-lab "
           "VM: backupmanager-lab only starts where this file exists AND it's a virtual machine",
           "  - path: /usr/local/bin/backupmanager-lab", "    permissions: '0755'", "    content: |",
           "      #!/bin/sh", "      # the guided practice-lab version of backupmanager (same program, --lab)",
           "      exec \"$HOME/backupmanager.py\" --lab \"$@\""]
    if vm != "cloud":   # fetch packages through lab-cloud's cache when it answers; straight from the internet if not
        out += ["  - path: /usr/local/bin/apt-proxy-detect", "    permissions: '0755'", "    content: |",
                "      #!/bin/bash", f"      timeout 2 bash -c '</dev/tcp/{cache.replace(':', '/')}' 2>/dev/null "
                f"&& echo http://{cache} || echo DIRECT",
                "  - path: /etc/apt/apt.conf.d/01lab-cache", "    content: |",
                '      Acquire::http::Proxy-Auto-Detect "/usr/local/bin/apt-proxy-detect";']
    run = ["runcmd:", "  - cat /etc/hosts.lab >> /etc/hosts"]
    if vm in ("main", "nas"):
        run += ["  - groupadd -f docker", "  - usermod -aG docker lab"]   # ready for when Docker is installed
    if vm in ("main", "desktop"):   # folders the exercises use, so nobody has to open a shell just to make them
        run += ["  - install -d -o lab -g lab /home/lab/cloud-sim /home/lab/cloud-sim/shared /home/lab/Documents /home/lab/shared"]
    if vm == "desktop":   # log straight in to an Xfce desktop as 'lab'
        out += ["  - path: /etc/lightdm/lightdm.conf.d/50-lab.conf", "    content: |", "      [Seat:*]",
                "      autologin-user=lab", "      autologin-session=xfce"]
        run += ["  - groupadd -f autologin", "  - usermod -aG autologin lab",
                "  - systemctl set-default graphical.target", "  - systemctl restart lightdm || true"]
    if vm == "cloud":
        out += ["  - path: /etc/default/minio", "    permissions: '0600'", "    content: |",
                "      MINIO_ROOT_USER=labadmin", "      MINIO_ROOT_PASSWORD=@@PW@@", "      MINIO_VOLUMES=/srv/minio",
                "      MINIO_OPTS=\"--console-address :9001\"",
                "  - path: /etc/systemd/system/minio.service", "    content: |", "      [Unit]",
                "      Description=MinIO (the lab's pretend cloud)", "      After=network-online.target",
                "      [Service]", "      EnvironmentFile=/etc/default/minio",
                "      ExecStart=/usr/local/bin/minio server $MINIO_OPTS $MINIO_VOLUMES", "      Restart=always",
                "      [Install]", "      WantedBy=multi-user.target",
                "  - path: /etc/systemd/system/ntfy-lab.service", "    content: |", "      [Unit]",
                "      Description=ntfy (the lab's alert inbox: open http://192.168.123.12:8080/lab-alerts)",
                "      After=network-online.target", "      [Service]",
                "      ExecStart=/usr/local/bin/ntfy serve --listen-http :8080 --base-url http://192.168.123.12:8080 "
                "--cache-file /var/cache/ntfy-lab.db", "      Restart=always", "      [Install]",
                "      WantedBy=multi-user.target"]
        v = LAB_NTFY_VERSION
        run += [f"  - curl -fsSL https://github.com/binwiederhier/ntfy/releases/download/v{v}/ntfy_{v}_linux_amd64.tar.gz"
                " | tar -xz -C /tmp",
                f"  - install -m 755 /tmp/ntfy_{v}_linux_amd64/ntfy /usr/local/bin/ntfy",
                "  - systemctl daemon-reload",
                "  - systemctl enable --now ntfy-lab"]
        run += ["  - curl -fsSL -o /usr/local/bin/minio https://dl.min.io/server/minio/release/linux-amd64/minio",
                "  - curl -fsSL -o /usr/local/bin/mc https://dl.min.io/client/mc/release/linux-amd64/mc",
                "  - chmod +x /usr/local/bin/minio /usr/local/bin/mc",
                "  - mkdir -p /srv/minio",
                "  - systemctl daemon-reload",
                "  - systemctl enable --now minio",
                "  - sleep 8",
                "  - mc alias set lab http://127.0.0.1:9000 labadmin '@@PW@@'",
                "  - mc mb -p lab/backups",
                "  - mc mb -p --with-lock lab/locked",
                "  - mc retention set --default GOVERNANCE 1d lab/locked"]
    return "\n".join(out + run) + "\n"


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


def lab_network_xml() -> str:
    hosts = "".join(f"      <host mac='52:54:00:b4:7a:{ip:02x}' name='lab-{n}' ip='{LAB_NET}.{ip}'/>\n"
                    for n, ip, _d in LAB_ALL_VMS)
    return (f"<network>\n  <name>bmlab</name>\n  <forward mode='nat'/>\n  <bridge name='virbr-bmlab' stp='on'/>\n"
            f"  <ip address='{LAB_NET}.1' netmask='255.255.255.0'>\n    <dhcp>\n"
            f"      <range start='{LAB_NET}.100' end='{LAB_NET}.200'/>\n{hosts}    </dhcp>\n  </ip>\n</network>\n")


LAB_COMMON_SH = r'''set -euo pipefail
cd "$(dirname "$(readlink -f "$0")")"
VIRSH="virsh -c qemu:///system"
POOL=/var/lib/libvirt/images/bmlab
VMS="@@VMS@@"
ip_of() { case "$1" in @@IPCASE@@ esac; }
'''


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
            if len(p) == 2 and p[1].isdigit():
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


def lab_files(distro: str = "ubuntu", ram_mb: int = 2048, root_gb: int = 20, data_gb: int = 5,
              bm_script: str = "", desktop: bool = False, store_kind: str = "dir",
              store: str = "/var/lib/libvirt/images/bmlab") -> dict[str, str]:
    """Every file of the lab folder: plain scripts you can read, run and delete without backupmanager."""
    name, url, osinfo = LAB_IMAGES[distro]
    vms = LAB_VMS + ([LAB_DESKTOP] if desktop else [])
    ipcase = " ".join(f"{n}) echo {LAB_NET}.{ip} ;;" for n, ip, _d in LAB_ALL_VMS)
    common = LAB_COMMON_SH.replace("@@VMS@@", " ".join(n for n, _i, _d in vms)).replace("@@IPCASE@@", ipcase) + \
        vm_store_sh(store_kind, store)
    order = sorted(vms, key=lambda v: v[0] != "cloud")    # lab-cloud first: it holds the package cache
    vm_lines = "\n".join(f"build_vm {n} {ip:02x} {d}" + (" gui" if n == "desktop" else "") +
                         ("\nwait_cache" if n == "cloud" else "") for n, ip, d in order)
    up = "#!/usr/bin/env bash\n# backupmanager practice lab — builds 3 throw-away VMs (libvirt/KVM).\n" + common + r'''
for t in virsh virt-install qemu-img curl ssh-keygen ssh; do
    command -v "$t" >/dev/null || { echo "Missing: $t — see README-LAB.md (Prerequisites)."; exit 1; }
done
$VIRSH list >/dev/null 2>&1 || { echo "Can't talk to libvirt (qemu:///system). Add yourself to the 'libvirt' group"
    echo "(sudo usermod -aG libvirt $USER), log out and in, and make sure libvirtd is running."; exit 1; }
[ -f id_lab ] || ssh-keygen -q -t ed25519 -N "" -C "backupmanager-lab" -f id_lab
[ -f lab-password ] || { (umask 077; echo '@@LABPW@@' > lab-password); }   # simple on purpose: a lab only your computer can reach
PUB=$(cat id_lab.pub); PW=$(cat lab-password)
store_prep || { echo "Couldn't prepare $STORE for the VMs' disks."; exit 1; }
BASE="$IMGDIR/base-@@DISTRO@@.img"
if ! sudo test -f "$BASE"; then
    if [ -n "${LAB_IMAGE:-}" ]; then          # an image you downloaded yourself (e.g. in a browser)
        echo ">>> Using $LAB_IMAGE as the @@NAME@@ image"
        sudo cp "$LAB_IMAGE" "$BASE" || { echo "Couldn't copy $LAB_IMAGE."; exit 1; }
    else
        echo ">>> Downloading @@NAME@@ (once, about 600 MB). Ctrl+C is safe: running this again resumes."
        # resume a broken download (-C -); a transfer slower than 50 KB/s for a minute is dropped and restarted
        # (often a slow mirror or a broken IPv6 route); after IPv6 fails it tries IPv4.
        got=""
        for ipv in "" -4 -4; do
            if sudo curl -fL $ipv -C - --retry 3 --retry-delay 5 --connect-timeout 20 \
                    --speed-limit 51200 --speed-time 60 -o "$BASE.part" "@@URL@@"; then got=1; break; fi
            echo "    slow or interrupted — trying again${ipv:+ (IPv4)}…"; sleep 3
        done
        if [ -z "$got" ]; then
            echo "The download keeps stalling. Download it yourself (browser, another network…):"
            echo "    @@URL@@"
            echo "then run:  LAB_IMAGE=/path/to/that/file ./lab-up.sh"
            exit 1
        fi
        sudo mv "$BASE.part" "$BASE"
    fi
fi
if ! $VIRSH net-info bmlab >/dev/null 2>&1; then
    $VIRSH net-define network.xml && $VIRSH net-autostart bmlab
fi
$VIRSH net-start bmlab >/dev/null 2>&1 || true
build_vm() {   # name, mac/ip byte (hex), number of extra data disks, [gui]
    local n=$1 mac=$2 nd=$3 gui=${4:-} disks=() look=(--graphics vnc,listen=127.0.0.1 --video virtio) mem=@@RAM@@
    if [ "$gui" = gui ]; then look=(--graphics spice --video virtio --channel spicevmc); mem=$(( mem < 3072 ? 3072 : mem )); fi
    if $VIRSH dominfo "lab-$n" >/dev/null 2>&1; then
        if [ "$($VIRSH domstate "lab-$n" 2>/dev/null)" != running ]; then
            $VIRSH start "lab-$n" >/dev/null && echo "lab-$n started"
        else
            echo "lab-$n is running"
        fi
        return
    fi
    echo ">>> lab-$n"
    disk_root "lab-$n" @@ROOT@@ "$BASE" || { echo "Couldn't make lab-$n's disk in $STORE."; exit 1; }
    for i in $(seq 1 "$nd"); do
        disk_data "lab-$n-data$i" @@DATA@@ || { echo "Couldn't make lab-$n's data disk $i."; exit 1; }
        disks+=(--disk "path=$(disk_path "lab-$n-data$i"),bus=virtio,serial=lab-$n-data$i,$(disk_opts)")
    done
    sed -e "s|@@PUBKEY@@|$PUB|" -e "s|@@PW@@|$PW|g" "user-data-$n.yaml" > "/tmp/bmlab-$n.yaml"
    virt-install --connect qemu:///system --name "lab-$n" --memory "$mem" --vcpus 2 --import \
        --disk "path=$(disk_path "lab-$n"),bus=virtio,$(disk_opts)" "${disks[@]}" \
        --network "network=bmlab,mac=52:54:00:b4:7a:$mac" --osinfo @@OSINFO@@ \
        --cloud-init "user-data=/tmp/bmlab-$n.yaml" "${look[@]}" --noautoconsole
    rm -f "/tmp/bmlab-$n.yaml"
}
wait_cache() {   # the other VMs download their packages through lab-cloud's cache — wait for it (10 minutes at most)
    local c=@@CACHE@@ t0=$SECONDS
    timeout 2 bash -c "</dev/tcp/${c%:*}/${c#*:}" 2>/dev/null && return 0
    echo ">>> Waiting for lab-cloud's package cache (so each package is downloaded once, not once per VM)..."
    until timeout 2 bash -c "</dev/tcp/${c%:*}/${c#*:}" 2>/dev/null; do
        [ $(( SECONDS - t0 )) -gt 600 ] && { echo "    not up after 10 minutes — the other VMs download directly."; return 0; }
        sleep 5
    done
    echo "    the cache is up ($(( (SECONDS - t0) / 60 ))m)"
}
''' + vm_lines + r'''
echo ">>> Waiting for the VMs' first boot: they install their packages (5-15 minutes; progress below)..."
SSHL=(ssh -i id_lab -o BatchMode=yes -o StrictHostKeyChecking=accept-new -o UserKnownHostsFile=known_hosts -o ConnectTimeout=5)
for n in $VMS; do
    ip=$(ip_of "$n"); t0=$SECONDS; last=0; up=""; netchk=""
    while :; do
        el=$(( SECONDS - t0 )); mm=$(printf '%dm%02ds' $((el / 60)) $((el % 60)))
        if [ "$($VIRSH domstate "lab-$n" 2>/dev/null)" != running ]; then
            echo "    lab-$n isn't running ($($VIRSH domstate "lab-$n" 2>&1)). Start it: virsh -c qemu:///system start lab-$n"
            break
        fi
        if st=$("${SSHL[@]}" "lab@$ip" "cloud-init status 2>/dev/null | sed -n 's/^status: //p'" 2>/dev/null); then
            [ -z "$up" ] && { up=1; echo "    lab-$n is up ($mm) — installing its packages…"; }
            case "$st" in
                done) echo "    lab-$n ready at $ip ($mm)"; break ;;
                error|degraded*) echo "    lab-$n finished with problems ($mm) — see: ./lab-ssh.sh $n sudo tail -40 /var/log/cloud-init-output.log"; break ;;
            esac
            if [ -z "$netchk" ] && [ "$el" -gt 240 ]; then
                netchk=1
                "${SSHL[@]}" "lab@$ip" "curl -sI --max-time 8 http://archive.ubuntu.com >/dev/null" 2>/dev/null || {
                    echo "    ⚠ lab-$n can't reach the internet, so it can't install anything. Usual cause: another"
                    echo "      firewall (Docker's sets forwarding to DROP) blocks the lab network virbr-bmlab. Check:"
                    echo "        sudo iptables -S FORWARD | head -3        (look for: -P FORWARD DROP)"
                    echo "      A fix to read first — it lets the lab network out, nothing else:"
                    echo "        sudo iptables -I DOCKER-USER -i virbr-bmlab -j ACCEPT; sudo iptables -I DOCKER-USER -o virbr-bmlab -j ACCEPT"; }
            fi
            if [ $(( el - last )) -ge 30 ]; then
                last=$el
                echo "      $mm: $("${SSHL[@]}" "lab@$ip" "sudo tail -n 1 /var/log/cloud-init-output.log 2>/dev/null | cut -c1-90" 2>/dev/null)"
            fi
        elif [ $(( el - last )) -ge 30 ]; then
            last=$el
            lease=$($VIRSH net-dhcp-leases bmlab 2>/dev/null | grep -c "$ip/") || true
            if [ "${lease:-0}" -gt 0 ]; then echo "      $mm: lab-$n has its address, SSH isn't answering yet (still booting)…"
            else echo "      $mm: lab-$n is booting (no network yet) — to watch it: virsh -c qemu:///system console lab-$n  (leave: Ctrl+])"; fi
        fi
        if [ "$el" -gt 1500 ]; then
            echo "    lab-$n still isn't ready after 25 minutes. Look at its screen: virsh -c qemu:///system console lab-$n"
            echo "    Run ./lab-up.sh again later — it carries on where it is (nothing is built twice)."
            break
        fi
        sleep 5
    done
done
BM="${BM_SCRIPT:-@@BM@@}"
if [ -n "$BM" ] && [ -f "$BM" ]; then
    for n in $VMS; do
        [ "$n" = main ] || [ "$n" = desktop ] || continue
        scp -q -i id_lab -o UserKnownHostsFile=known_hosts "$BM" "lab@$(ip_of "$n"):backupmanager.py"
        ssh -i id_lab -o UserKnownHostsFile=known_hosts "lab@$(ip_of "$n")" chmod +x backupmanager.py
        echo "    backupmanager copied to lab-$n (~/backupmanager.py)"
    done
fi
cat <<EOF

The lab is up.
  Log in:        ./lab-ssh.sh main      (or nas, cloud)
  A VM's screen: virt-manager › double-click it (a text login: user lab), or  virsh -c qemu:///system console lab-main
  Start the app: ./lab-ssh.sh main ./backupmanager.py
  Password for everything in the lab:  $(cat lab-password)   (user lab on every VM, MinIO, encryption…)
  Pretend cloud: MinIO (S3) at http://$(ip_of cloud):9000 — access key labadmin, secret = the same password
                 buckets: backups (normal), locked (Object Lock: nothing can be deleted for a day)
                 web console: http://$(ip_of cloud):9001
  Alert inbox:   http://$(ip_of cloud):8080/lab-alerts   (ntfy — open it in your browser)
  Exercises:     README-LAB.md, or 🧪 Practice Lab in backupmanager
  Before the disaster test:  ./lab-snapshot.sh before-dr     Undo:  ./lab-snapshot.sh --revert before-dr
  Remove it all: ./lab-down.sh
EOF
'''
    up = (up.replace("@@DISTRO@@", distro).replace("@@NAME@@", name).replace("@@URL@@", url)
          .replace("@@ROOT@@", str(int(root_gb))).replace("@@DATA@@", str(int(data_gb)))
          .replace("@@RAM@@", str(int(ram_mb))).replace("@@LABPW@@", LAB_PASSWORD)
          .replace("@@CACHE@@", f"{LAB_NET}.12:{LAB_APT_CACHE_PORT}").replace("@@OSINFO@@", osinfo).replace("@@BM@@", bm_script))
    down = "#!/usr/bin/env bash\n# Removes the practice lab: its VMs, their disks and the bmlab network. Nothing else.\n" \
        + common + r'''
ALL=0; [ "${1:-}" = "--all" ] && ALL=1     # --all: also the downloaded base image
for n in $VMS; do
    $VIRSH destroy "lab-$n" >/dev/null 2>&1 || true
    $VIRSH undefine "lab-$n" --snapshots-metadata --nvram >/dev/null 2>&1 || \
        $VIRSH undefine "lab-$n" >/dev/null 2>&1 || true
    disk_rm "lab-$n"; for i in 1 2 3 4 5; do disk_rm "lab-$n-data$i"; done
    echo "removed lab-$n"
done
$VIRSH net-destroy bmlab >/dev/null 2>&1 || true
$VIRSH net-undefine bmlab >/dev/null 2>&1 || true
[ "$ALL" = 1 ] && store_destroy
rm -f known_hosts
echo "The lab is gone.$([ "$ALL" = 1 ] || echo ' (The downloaded image is kept for next time — ./lab-down.sh --all removes it.)')"
'''
    rebuild = "#!/usr/bin/env bash\n# Disaster drill: wipe ONE lab VM back to a blank install (its data disks too, unless --keep-data).\n" \
        + common + r'''
n=${1:?usage: ./lab-rebuild.sh main|nas|cloud [--keep-data]}
KEEP=0; [ "${2:-}" = "--keep-data" ] && KEEP=1
$VIRSH destroy "lab-$n" >/dev/null 2>&1 || true
$VIRSH undefine "lab-$n" --snapshots-metadata >/dev/null 2>&1 || $VIRSH undefine "lab-$n" >/dev/null 2>&1 || true
disk_rm "lab-$n"
[ "$KEEP" = 1 ] || for i in 1 2 3 4 5; do disk_rm "lab-$n-data$i"; done
ssh-keygen -q -R "$(ip_of "$n")" -f known_hosts 2>/dev/null || true
echo "lab-$n is gone — building a fresh one..."
exec ./lab-up.sh
'''
    snap = "#!/usr/bin/env bash\n# Snapshot every lab VM (or revert to a snapshot): ./lab-snapshot.sh NAME | --revert NAME | --list\n" \
        + common + r'''
if [ "$STORE_KIND" = zvol ]; then   # raw zvols: ZFS snapshots of every lab disk (the VMs are switched off to go back)
    case "${1:-}" in
        --list) $SUDO zfs list -H -t snapshot -o name -r "$STORE" | sed 's/.*@//' | sort -u ;;
        --revert)
            for n in $VMS; do $VIRSH destroy "lab-$n" >/dev/null 2>&1 || true; done
            for z in $($SUDO zfs list -H -o name -t volume -r "$STORE"); do
                $SUDO zfs rollback -r "$z@${2:?name}" && echo "$z reverted"
            done
            for n in $VMS; do $VIRSH start "lab-$n" >/dev/null 2>&1 && echo "lab-$n started"; done ;;
        "") echo "usage: ./lab-snapshot.sh NAME | --revert NAME | --list"; exit 1 ;;
        *) $SUDO zfs snapshot -r "$STORE@$1" && echo "snapshot $1 of every lab disk (ZFS)" ;;
    esac
    exit
fi
case "${1:-}" in
    --list) for n in $VMS; do echo "lab-$n:"; $VIRSH snapshot-list "lab-$n" --name; done ;;
    --revert) for n in $VMS; do $VIRSH snapshot-revert "lab-$n" "${2:?name}" --running && echo "lab-$n reverted"; done ;;
    "") echo "usage: ./lab-snapshot.sh NAME | --revert NAME | --list"; exit 1 ;;
    *) for n in $VMS; do $VIRSH dominfo "lab-$n" >/dev/null 2>&1 || continue
           $VIRSH snapshot-create-as "lab-$n" "$1" >/dev/null && echo "lab-$n: snapshot $1"; done ;;
esac
'''
    sshs = "#!/usr/bin/env bash\n# ./lab-ssh.sh main|nas|cloud [command]\n" + common + r'''
n=${1:?usage: ./lab-ssh.sh main|nas|cloud [command]}; shift
exec ssh -t -i id_lab -o UserKnownHostsFile=known_hosts "lab@$(ip_of "$n")" "$@"
'''
    files = {"lab-up.sh": up, "lab-down.sh": down, "lab-rebuild.sh": rebuild, "lab-snapshot.sh": snap,
             "lab-ssh.sh": sshs, "network.xml": lab_network_xml(), "README-LAB.md": lab_readme(distro)}
    for n, _ip, _d in vms:
        files[f"user-data-{n}.yaml"] = lab_user_data(n, distro, desktop)
    files["lab-guide.py"] = lab_guide_py()
    return files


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


# ---------------------------------------------------------------- place
def cmd_place():
    src = DR + "/restore"
    placed, aside = [], []

    def place(rel):
        p = "/" + rel
        full = os.path.join(src, rel)
        isdir = os.path.isdir(full) and not os.path.islink(full)
        if is_safe(p):
            os.makedirs(os.path.dirname(p) or "/", exist_ok=True)
            rc, _o, err = run(["rsync", "-a", "--numeric-ids", full + ("/" if isdir else ""), p + ("/" if isdir else "")])
            (placed if rc == 0 else aside).append(p)
            if rc:
                log(f"couldn't place {p}: {err.strip()[-200:]}")
            return
        if isdir and any(t.startswith(p + "/") for t in SAFE_TOP):
            for c in sorted(os.listdir(full)):
                place(rel + "/" + c)
            return
        dest = DR + "/from-backup" + p
        os.makedirs(os.path.dirname(dest), exist_ok=True)
        run(["rsync", "-a", "--numeric-ids", full + ("/" if isdir else ""), dest + ("/" if isdir else "")])
        aside.append(p)

    if os.path.isdir(src):
        for c in sorted(os.listdir(src)):
            place(c)
    with open(DR + "/placed.json", "w") as fh:
        json.dump({"placed": placed, "aside": aside}, fh)
    log(f"placed {len(placed)} folder(s); kept {len(aside)} system folder(s) aside in {DR}/from-backup")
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
                run(["cp", "-a", full, dest])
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
    rc, out, _e = run(compose_cmd(st) + ["ps", "-a", "--format", "json"], timeout=60)
    out = out.strip()
    if rc != 0 or not out:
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
    for n in cfg.get("services") or {}:
        if container.endswith((f"-{n}-1", f"_{n}_1")) or container == n:
            return n
    return None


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
def wait_db(cid, kind, user, secs=180):
    end = time.time() + secs
    while time.time() < end:
        if kind == "postgres":
            rc, _o, _e = run(["docker", "exec", cid, "pg_isready", "-U", user or "postgres"], timeout=20)
        elif kind == "mysql":
            rc, _o, _e = run(["docker", "exec", cid, "sh", "-c", 'A=$(command -v mariadb-admin || command -v mysqladmin);'
                              ' MYSQL_PWD="${MYSQL_ROOT_PASSWORD:-$MARIADB_ROOT_PASSWORD}" "$A" ping -uroot --silent'], timeout=20)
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


def db_tables(cid, kind, user, dbname=""):
    """{database: number of tables}"""
    out = {}
    if kind == "postgres":
        rc, dbs, _e = run(["docker", "exec", cid, "psql", "-U", user or "postgres", "-d", dbname or "postgres", "-Atc",
                           "select datname from pg_database where not datistemplate and datname <> 'postgres'"],
                          timeout=60)
        for d in dbs.split() if rc == 0 else []:
            rc2, n, _e = run(["docker", "exec", cid, "psql", "-U", user or "postgres", "-d", d, "-Atc",
                              "select count(*) from information_schema.tables where table_schema not in "
                              "('pg_catalog','information_schema')"], timeout=60)
            if rc2 == 0 and n.strip().isdigit():
                out[d] = int(n.strip())
    elif kind == "mysql":
        inner = 'M=$(command -v mariadb || command -v mysql); MYSQL_PWD="${MYSQL_ROOT_PASSWORD:-$MARIADB_ROOT_PASSWORD}" exec "$M" -uroot -N'
        sql = (b"select table_schema, count(*) from information_schema.tables where table_schema not in "
               b"('mysql','information_schema','performance_schema','sys') group by table_schema;\n")
        rc, txt, _e = run(["docker", "exec", "-i", cid, "sh", "-c", inner], timeout=60, inp=sql)
        for line in txt.splitlines() if rc == 0 else []:
            p = line.split()
            if len(p) == 2 and p[1].isdigit():
                out[p[0]] = int(p[1])
    return out


def fresh_data(svc_cfg, notes):
    """A database service with a dump starts empty: its restored data folder is moved aside."""
    for v in svc_cfg.get("volumes") or []:
        if not isinstance(v, dict) or v.get("type") != "bind":
            continue
        tgt, src = v.get("target", ""), v.get("source", "")
        if tgt.rstrip("/") in ("/var/lib/postgresql/data", "/var/lib/postgresql", "/var/lib/mysql", "/data/db") \
                and os.path.isdir(src) and os.listdir(src):
            os.rename(src, src.rstrip("/") + ".from-backup")
            os.makedirs(src, exist_ok=True)
            notes.append(f"its database files from the backup were moved aside ({src}.from-backup) — the dump is "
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
        busy = [r for r in rows if r.get("State") not in ("running", "exited") or r.get("Health") == "starting"]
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


def summarize(st, res):
    rows = wait_up(st)
    res["containers"] = [{"name": r.get("Name", ""), "service": r.get("Service", ""), "state": r.get("State", ""),
                          "health": r.get("Health", "")} for r in rows]
    for r in rows:
        for p in r.get("Publishers") or []:
            if p.get("PublishedPort") and p.get("Protocol", "tcp") == "tcp" and \
                    {"service": r.get("Service"), "port": p["PublishedPort"]} not in res["ports"]:
                res["ports"].append({"service": r.get("Service"), "port": p["PublishedPort"]})
    for p in res["ports"]:
        code, _b = probe(p["port"])
        p["http"] = code
    bad = [c for c in res["containers"] if c["state"] != "running" or c["health"] == "unhealthy"]
    res["ok"] = bool(res["containers"]) and not bad and all(d.get("loaded", True) for d in res["dbs"])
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
    run(compose_cmd(st) + ["down", "-v", "--remove-orphans"], timeout=300)
    if st.get("immich"):
        run_immich(st, cfg, svcs, res)
    else:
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
            rc, detail, nerr = load_dump(cid, kind, d.get("user"), dump)
            res["dbs"].append({"service": svc, "dump": dump, "loaded": rc == 0, "detail": detail, "errors": nerr})
        rc, out, err = run(compose_cmd(st) + ["up", "-d", *svcs], timeout=1800)
        if rc:
            res["notes"].append("starting it reported: " + (err or out).strip()[-400:])
    summarize(st, res)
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
        x = newest_dump(d)
        if x:
            dumps.append(x)
    dumps = sorted(set(dumps), key=os.path.getmtime)
    if not svc_db or not svc_srv:
        res["notes"].append("this doesn't look like a standard Immich stack (no database or server service)")
    run(compose_cmd(st) + ["create", *svcs], timeout=900)
    if dumps and svc_db:
        if os.path.isdir(dbdata) and os.listdir(dbdata):
            os.rename(dbdata, dbdata.rstrip("/") + ".from-backup")
            res["notes"].append(f"Immich's database files from the backup were moved aside ({dbdata}.from-backup)")
        os.makedirs(dbdata, exist_ok=True)
        run(compose_cmd(st) + ["up", "-d", svc_db], timeout=600)
        cid = container_of(st, svc_db)
        if wait_db(cid, "postgres", user):
            im["dump"] = dumps[-1]
            log(f"loading Immich's database from {os.path.basename(dumps[-1])} (Immich's documented restore steps)")
            rc, detail, nerr = load_dump(cid, "postgres", user, dumps[-1], immich=True)
            res["dbs"].append({"service": svc_db, "dump": dumps[-1], "loaded": rc == 0, "detail": detail,
                               "errors": nerr})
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
    summarize(st, res)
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
                  f"    sudo -E restic --no-lock restore {src.get('short_id', 'latest')} --target /dr/scratch/{si} "
                  + " ".join("--include " + q(p) for it in items[:6] for p in (it.get("files_only") or [it["path"]])[:3])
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
                fh.write("\n".join(incl) + "\n")
            cmd = ["restic", "--no-lock", "restore", src["snap_id"], "--target", tgt, "--include-file", DR + "/incl.txt"]
        else:
            cmd = ["restic", "--no-lock", "restore", src["snap_id"], "--target", tgt] + \
                [a for p in incl for a in ("--include", p)]
        print("   restoring… (restic's own progress below)", flush=True)
        r = subprocess.run(cmd, env=env)
        rec["secs"] = round(time.time() - t0)
        rec["rc"] = r.returncode
        rec["ok"] = r.returncode in (0, 3)
        maps = {it["path"]: it["target"] for it in items}
        for it in items:
            for p in it.get("files_only") or [it["path"]]:
                got = tgt + p
                if not os.path.lexists(got):
                    continue
                t = it["target"] + p[len(it["path"]):] if p.startswith(it["path"]) else p
                dest = t if is_safe(t) else DR + "/from-backup" + t
                os.makedirs(os.path.dirname(dest), exist_ok=True)
                isdir = os.path.isdir(got) and not os.path.islink(got)
                run(["rsync", "-a", "--numeric-ids", got + ("/" if isdir else ""), dest + ("/" if isdir else "")],
                    timeout=86400)
        run(["rm", "-rf", tgt], timeout=3600)
        _rc, du, _e = run(f"du -sb {' '.join(q(i['target']) for i in items if os.path.exists(i['target']))} "
                          "2>/dev/null | awk '{s+=$1} END {print s+0}'", timeout=3600)
        rec["bytes"] = int((du.strip() or "0").split()[0]) if du.strip() else 0
        result[key] = rec
        print(f"   {'✅' if rec['ok'] else '⚠️'} done in {rec['secs']} s (restic exit code {r.returncode})")
        del maps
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
'''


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
                "filter": ["--tag", tags[0] if copy else tags[i], "--host", socket.gethostname()], "maps": [],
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


def dr_walk(ctx: dict, snap: dict) -> tuple[list[tuple[str, str, int]], str]:
    """Every file and folder in a snapshot: (path, 'dir'|'file', size)."""
    kind = ctx.get("kind", "restic")
    out: list[tuple[str, str, int]] = []
    if kind == "restic":
        rc, txt = _run_quiet(restic_ctx_cmd(ctx, "ls", "--json", snap["id"]), timeout=7200)
        for n in restic_json_lines(txt):
            if n.get("struct_type", "node") == "node" and "path" in n:
                out.append((n["path"], "dir" if n.get("type") == "dir" else "file", int(n.get("size") or 0)))
        return out, "" if rc == 0 else txt[-400:]
    if kind == "borg":
        r = subprocess.run(["borg", "list", "--json-lines", f"::{snap['id']}"], capture_output=True, text=True,
                           env=_ctx_env(ctx), timeout=7200)
        for line in r.stdout.splitlines():
            try:
                it = json.loads(line)
            except ValueError:
                continue
            out.append(("/" + it.get("path", "").lstrip("/"), "dir" if it.get("type") == "d" else "file",
                        int(it.get("size") or 0)))
        return out, "" if r.returncode == 0 else (r.stderr or "")[-400:]
    src = (snap.get("paths") or ["/"])[0].rstrip("/") or "/"
    r = subprocess.run(["kopia", "ls", "-l", "-r", snap["root"]], capture_output=True, text=True, env=_ctx_env(ctx),
                       timeout=7200)
    for line in r.stdout.splitlines():
        m = re.match(r"^(\S+)\s+(\d+)\s+(\d{4}-\d\d-\d\d \d\d:\d\d:\d\d)\s+\S+\s+\S+\s+(.+)$", line)
        if m:
            name = m.group(4).rstrip("/")
            out.append((src.rstrip("/") + "/" + name, "dir" if m.group(1).startswith("d") else "file", int(m.group(2))))
    return out, "" if r.returncode == 0 else (r.stderr or "")[-400:]


def dr_read(ctx: dict, snap: dict, path: str) -> str | None:
    """A small file's text from a snapshot (compose files, .env)."""
    kind = ctx.get("kind", "restic")
    try:
        if kind == "restic":
            rc, txt = _run_quiet(restic_ctx_cmd(ctx, "dump", snap["id"], path), timeout=300)
        elif kind == "borg":
            r = subprocess.run(["borg", "extract", "--stdout", f"::{snap['id']}", path.lstrip("/")], capture_output=True,
                               text=True, env=_ctx_env(ctx), timeout=300)
            rc, txt = r.returncode, r.stdout
        else:
            src = (snap.get("paths") or ["/"])[0].rstrip("/")
            r = subprocess.run(["kopia", "show", snap["root"] + path[len(src):]], capture_output=True, text=True,
                               env=_ctx_env(ctx), timeout=300)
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
                  stack_dirs: set[str] = frozenset()) -> list[dict]:
    """What to do with each folder: 'restore' (copied into the VM), 'share' (read-only, too big) or 'skip'.
    A big folder is shared whole — unless a container stack or database files are inside: then it's looked into, its
    small parts restored and its big parts shared."""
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
            out.append({"path": d, "size": sum(s for _p, s in loose), "action": "restore",
                        "files_only": [p for p, _s in loose][:2000]})
        for k in sub:
            visit(k, depth + 1)

    for r in roots:
        r = "/" + r.strip("/")
        if r in sizes:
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
        free = int(out.strip()) if rc == 0 and out.strip().isdigit() else None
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
    for _ in $(seq 1 60); do [ "$($VIRSH domstate "$VM" 2>/dev/null)" = "shut off" ] && return 0; sleep 3; done
    $VIRSH destroy "$VM" >/dev/null 2>&1 || true
}

down() {
    $VIRSH destroy "$VM" >/dev/null 2>&1 || true
    $VIRSH undefine "$VM" --nvram >/dev/null 2>&1 || $VIRSH undefine "$VM" >/dev/null 2>&1 || true
    gateway_stop
    mountpoint -q "$STAGE/full" 2>/dev/null && $SUDO umount -l "$STAGE/full"
    disk_rm "$VM"; disk_rm "$VM-data"
    "$BM_PY" "$BM" --dr-unstage "$PWD" || true
    rm -f known_hosts
    echo "The rehearsal VM, its disk and the restored files are gone."
}

build() {
    for t in virsh virt-install virt-xml qemu-img curl ssh scp rsync; do
        command -v "$t" >/dev/null || die "missing: $t (see README.md)"
    done
    VFS=$(command -v virtiofsd || ls /usr/libexec/virtiofsd /usr/lib/qemu/virtiofsd 2>/dev/null | head -1)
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
        $SUDO curl -fL -o "$BASE.part" "@@IMGURL@@" && $SUDO mv "$BASE.part" "$BASE" || die "the download failed"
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
    if grep -q '"kind": "backrest"' plan.json; then $SUDO -v || die "sudo is needed for Backrest plans"; G=($SUDO "${G[@]}"); fi
    "${G[@]}" > gateway.log 2>&1 & echo $! > gateway.pid
    for _ in $(seq 1 30); do [ -s gateway.json ] && break; sleep 1; done
    [ -s gateway.json ] || die "the read-only gateway didn't start (see gateway.log)"
    FW=$(python3 -c 'import json,sys; print(" ".join("-R %d:127.0.0.1:%d" % (v["vm_port"], v["host_port"]) for v in json.load(open(sys.argv[1])).values()))' gateway.json)
    # shellcheck disable=SC2086
    ssh "${SSHO[@]}" -N -o ExitOnForwardFailure=yes -o ServerAliveInterval=30 $FW "dr@$IP" & echo $! > tunnel.pid
    sleep 2
}

gateway_stop() {
    for f in tunnel.pid gateway.pid; do
        [ -f "$f" ] && { kill "$(cat "$f")" 2>/dev/null || $SUDO kill "$(cat "$f")" 2>/dev/null; rm -f "$f"; }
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
        rm -f timings.txt report.json report.txt images.txt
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
            if n and n.isdigit():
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
    for si, src in enumerate(plan["sources"]):
        ctx = dr_ctx(state, src)
        if not ctx:
            notes.append(f"❌ {src['label']}: that job doesn't exist any more")
            rc_all = 1
            continue
        items = [it for it in plan["items"] if it.get("src") == si]
        rest = [it for it in items if it["action"] == "restore"]
        if plan.get("mode") == "scratch" and ctx["kind"] == "restic":
            hints = []
            for st in plan.get("stacks") or []:
                for f in (st["file"], st["dir"] + "/.env"):
                    sp = dr_unmap(f, ctx.get("maps") or [])
                    if any(it["action"] == "scratch" and (sp == it["path"] or sp.startswith(it["path"].rstrip("/") + "/"))
                           for it in items):
                        hints.append((sp, f))
            for sp, real in hints:
                txt = dr_read(ctx, {"id": src["snap_id"]}, sp)
                if txt is not None:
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
                fh.write("\n".join(incl) + "\n")
            os.chmod(lst, 0o644)
            cmd = restic_ctx_cmd(ctx, "--no-lock", "restore", src["snap_id"], "--target", str(restore), "--include-file",
                                 lst) if restic_version() >= (0, 17, 0) else \
                restic_ctx_cmd(ctx, "--no-lock", "restore", src["snap_id"], "--target", str(restore),
                               *[a for p in incl for a in ("--include", p)])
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
        maps = ctx.get("maps") or []
        for it in rest:
            for p in it.get("files_only") or [it["path"]]:
                got = restore / p.lstrip("/")
                dest = tree / dr_target(p, maps).lstrip("/")
                if got.exists() or got.is_symlink():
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
            ok = subprocess.run(_dr_sudo() + ["mount", "--bind", dest, str(mp)]).returncode == 0 and \
                subprocess.run(_dr_sudo() + ["mount", "-o", "remount,bind,ro", str(mp)]).returncode == 0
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
                dest.parent.mkdir(parents=True, exist_ok=True)
                shutil.copy2(f, dest)
        notes.append(f"⚠️ {hf['name']}: its compose file isn't in your backups — taken from this computer for the "
                     "rehearsal (in a real disaster it would be gone)")
    if full:   # what goes into the VM before the data disk does: the compose files (to know the images)
        mins = []
        for st in plan.get("stacks") or []:
            for f in (st["file"], st["dir"] + "/.env"):
                if (tree / f.lstrip("/")).exists():
                    mins.append(f.lstrip("/"))
        (work / "min-files.txt").write_text("\n".join(mins) + "\n")
    (stage / "shares.json").write_text(json.dumps(shares, indent=1))
    (folder / "stage-notes.json").write_text(json.dumps(notes))
    for n in notes:
        print(n)
    print(f"\nRestored into {tree}; {len(shares)} folder(s) to share read-only.", flush=True)
    return rc_all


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
            os.kill(int(pidf.read_text()), signal.SIGTERM)
    time.sleep(1)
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
            L.append(f"     containers: {run_n} of {len(cs)} running")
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
                         f"{_fmt_dur(r.get('secs') or 0)}" + (f" (restic exit code {r.get('rc')})" if not r.get("ok") else ""))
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
    with contextlib.suppress(Exception):
        st = load_state()
        for r in st.get("rehearsals") or []:
            if r.get("dir") == str(folder):
                r.update(last_run=time.time(), last_ok=ok)
        save_state(st)
    return 0 if ok else 1


def run_dr_auto(folder: Path) -> int:
    """The monthly rehearsal: all the way, then removed again; the report goes to 🔔 Notifications."""
    env = {**os.environ, "BM_UNATTENDED": "1"}
    subprocess.run(["bash", str(folder / "rehearse.sh"), "all"], env=env, cwd=folder,
                   stdout=open(folder / "last-run.log", "w"), stderr=subprocess.STDOUT)
    text, ok = dr_report_text(folder)
    subprocess.run(["bash", str(folder / "rehearse.sh"), "down"], env=env, cwd=folder, stdout=subprocess.DEVNULL,
                   stderr=subprocess.DEVNULL)
    state = load_state()
    send_notifications(state, f"🚑 Recovery rehearsal — {socket.gethostname()}" + ("" if ok else " (problems)"),
                       text[:3800], ok=ok, source="Recovery rehearsal")
    return 0 if ok else 1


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
    py = str(VENV_PYTHON) if VENV_PYTHON.exists() else (shutil.which("python3") or sys.executable)
    SYSTEMD_USER_DIR.mkdir(parents=True, exist_ok=True)
    (SYSTEMD_USER_DIR / f"{base}.service").write_text(
        f"[Unit]\nDescription=backupmanager: monthly recovery rehearsal {r['name']}\n\n"
        f"[Service]\nType=oneshot\nExecStart={py} {CFGBAK_JOB_BIN} --dr-auto {shlex.quote(r['dir'])}\n"
        "TimeoutStartSec=6h\n")
    timer.write_text("[Unit]\nDescription=Monthly recovery rehearsal\n\n[Timer]\nOnCalendar=Sun *-*-01..07 03:23\n"
                     "Persistent=true\n\n[Install]\nWantedBy=timers.target\n")
    run_systemctl_user("daemon-reload")
    ok, out = run_systemctl_user("enable", "--now", timer.name)
    return ok, ("Every first Sunday of the month at 03:23." if ok else out)


# --- 🧪 PRACTICE LAB EXERCISES: the steps, their checks, the guide window, the faults ---
LAB_EXERCISES: list[dict] = [
    {"id": "start", "title": "Find your way around", "where": "lab-main", "intro": 'This lab is a small pretend network of throw-away virtual machines: lab-main (where you are now), lab-nas (a file server), lab-cloud (a pretend cloud) and maybe lab-desktop. Nothing here can hurt your real computer, so try things — break them, even. Every exercise is a few steps; finished steps tick themselves.',
     "tasks": [
        ("You're running backupmanager-lab on lab-main. This panel follows you: it shows what to do next, "
         "▶ Take me there opens the right page, and finished steps tick themselves.", "view-home", "started"),
        ("Open the ≡ menu (top left) and look through the categories; Ctrl+P finds any page or button by name. "
         "Then tick this step (✔).", "view-home", "")]},
    {"id": "ssh", "title": "SSH: log in to the other machines with a key", "where": "lab-main → lab-nas, lab-cloud",
     "intro": 'SSH is how one Linux computer logs in to another. A KEY is a pair of files: a private one that stays on lab-main and a public one you put on the other machine once. After that, lab-main logs in without a password — which is what backups, copies and remote checks need, because nobody is there to type it. There are two ways to tell backupmanager about a machine — type its name in, or let it search the network — and you\'ll use both.',
     "tasks": [
        ("Way 1 — type the host in yourself (lab-nas).\n"
         "  1. @@MENU:view-ssh@@. No key under 'Local SSH Keys' yet? + Generate New Key: type ed25519, keep the "
         "name id_ed25519, and just press Enter at the passphrase questions.\n"
         "  2. ≡ Actions › ➕ Add Host… › ✏️ Type the address:  Address  lab-nas   Log in as  lab   Key login  'Set it up now' "
         "› Add Host.\n"
         "  3. It asks for the password ONCE:  @@LABPW@@  (the same on every lab VM).\n"
         "  4. Then it asks '☁️ Configure an rclone remote for this host?' — press Cancel this time. You'll make "
         "lab-nas's remote by hand in the next exercise (⚙️ Remote Setup), so you see both ways.",
         "view-ssh", "ssh:lab-nas"),
        ("Way 2 — let backupmanager search for the host (lab-cloud).\n"
         "  1. ≡ Actions › ➕ Add Host… › 🔍 Scan my network.  Range: 192.168.123.0/24 (the lab network — if another network is "
         "shown, pick this one under Network) › 🔍 Scan.\n"
         "  2. It lists every machine that runs an SSH server. Tick only the row for lab-cloud (192.168.123.12) — "
         "Enter or a click ticks it.\n"
         "  3. Log in as:  lab   › Continue to Key Setup →  and the password  @@LABPW@@  once more.\n"
         "  4. This time say yes when it asks '☁️ Configure an rclone remote for this host?': 'Create the SFTP "
         "remote automatically', Remote name:  lab-cloud  › Continue.\n"
         "From now on no password is ever needed — that's what every remote feature relies on.",
         "view-ssh", "ssh:lab-cloud"),
        ("Check: the rclone remote lab-cloud now exists — it's in the SSH page's hosts list and on "
         "@@MENU:view-remotes@@. That was the quick way to make a remote. (Pressed Cancel by mistake? Select "
         "lab-cloud in the hosts list › ☁️ Create rclone Remote for Host….)", "view-ssh", "sftp:lab-cloud")]},
    {"id": "rclone", "title": "rclone: connect three kinds of 'cloud'", "where": "lab-main",
     "intro": "rclone is the program that talks to storage somewhere else: a cloud service (Google Drive, Backblaze, "
              "Amazon S3…), another computer, or just a folder. Each place you set up is called a REMOTE — a short "
              "name, like lab-s3, that stands for 'this storage, with these login details'. Once a remote exists, "
              "every backup, sync and mount can use it by name, e.g. lab-s3:backups. The lab has pretend clouds, so "
              "you can try the three most common kinds without an account anywhere. You already made one remote "
              "the quick way (lab-cloud, in exercise 2); here you make them by hand, which works for every kind: "
              "⚙️ Remote Setup › ➕ Add a NEW remote, a name and a type, then the few details that type needs.",
     "tasks": [
        ("Remote 1 — another computer, over SSH (rclone calls this SFTP). It's how you'd back up to a NAS or a "
         "friend's server.\n"
         "  1. @@MENU:view-remotes@@ › ⚙️ Remote Setup › ➕ Add a NEW remote.\n"
         "  2. Name: lab-sftp    Storage type: sftp    › Next\n"
         "  3. At the top, 'Pick a host you've already set up' lists the hosts from exercise 2. Choose "
         "lab@lab-nas — it fills in these three for you (or type them; key_file has a 📂 Browse… button that opens "
         "your ~/.ssh folder):\n"
         "       host: lab-nas\n"
         "       user: lab\n"
         "       key_file: ~/.ssh/id_ed25519   (the key from exercise 2 — so no password is stored)\n"
         "     Leave everything else empty.\n"
         "  4. Create. A terminal shows rclone's answer — press Enter to come back.\n"
         "  5. Two questions follow, one after the other:\n"
         "       '🔐 lab-sftp: is ready. Add an encrypted folder on it too?' — choose  ✖ No — keep lab-sftp: plain\n"
         "       '🔎 Look for existing backups?' — Cancel (a new remote has nothing to find yet).\n"
         "Test it: Enter on lab-sftp in the list › 🧪 Test it. You should see '✅ It works' and what's in lab's home "
         "folder on lab-nas: hidden files such as .bashrc and .profile, and the .ssh/ folder (where exercise 2 put "
         "your key). That's lab-nas, seen through rclone. An ❌ with 'permission denied' means the key isn't set up "
         "on lab-nas — go back to exercise 2. 📂 Browse Selected Remote… lets you look around inside.", "view-remotes",
         "remote:lab-sftp"),
        ("Remote 2 — S3 object storage, the kind Amazon S3, Backblaze B2 and Wasabi sell. The lab-cloud machine "
         "runs MinIO, a small S3 server, so this one is a real S3 remote.\n"
         "  1. ⚙️ Remote Setup › ➕ Add a NEW remote.\n"
         "  2. Name: lab-s3    Storage type: s3    › Next\n"
         "  3. Provider: Minio    › Next\n"
         "  4. Fill in only these, leave everything else empty:\n"
         "       access_key_id: labadmin\n"
         "       secret_access_key: @@LABPW@@\n"
         "       endpoint: http://lab-cloud:9000\n"
         "  5. Create, then Enter to come back. It asks 'Add an encrypted folder on it too?' — that's the next "
         "step, so read it before you answer.\n"
         "MinIO already has two buckets (an S3 word for top-level folders): backups and locked — 🧪 Test it on "
         "lab-s3 shows them.",
         "view-remotes", "remote:lab-s3"),
        ("Encrypt it. Right after lab-s3 was made, the app asks 'Add an encrypted folder on it too?' — choose "
         "🔐 Yes — make 'lab-s3-crypt:'. (Missed it? Select lab-s3 in the list › 🔐 Add Encryption to Selected "
         "Remote…)\n"
         "       Name of the encrypted remote: lab-s3-crypt\n"
         "       Store the encrypted files in: a folder of its own\n"
         "       Folder name: backups/crypt\n"
         "       Passwords: Make strong ones for me   (in the lab they're simply @@LABPW@@)\n"
         "After the passwords window it asks '🔎 Look for existing backups?' — Cancel.\n"
         "What you get: a SECOND remote, lab-s3-crypt, that sits on top of lab-s3. Anything saved through it is "
         "scrambled — file contents and names — before it leaves this computer, so the cloud only ever sees "
         "gibberish. You'll see that with your own eyes in the next exercise.", "view-remotes", "crypt:lab-s3"),
        ("Remote 3 — a remote named lab-local that is really just a folder on this computer. It acts like a "
         "'cloud' without being one: handy for trying things out, and the same idea as pointing a backup at a USB "
         "drive. rclone calls this type 'alias' (another name for a folder).\n"
         "  1. ⚙️ Remote Setup › ➕ Add a NEW remote.\n"
         "  2. Name: lab-local   (that's the remote's name)    Storage type: alias    › Next\n"
         "  3. remote: /home/lab/cloud-sim   (the lab made this folder; on a lab built before Dec 2026: mkdir ~/cloud-sim in a lab-main shell first)\n"
         "  4. Create. A folder can't get an encrypted twin here, so the only question is '🔎 Look for existing "
         "backups?' — Cancel.\n"
         "Done: the Remotes page lists lab-cloud, lab-sftp, lab-s3, lab-s3-crypt and lab-local. Names you'll use "
         "from now on.", "view-remotes", "remote:lab-local")]},
    {"id": "mount", "title": "Mounts, and moving a mount point", "where": "lab-main", "intro": "Mounting makes storage look like a normal folder: open ~/cloud and you're really looking at lab-s3. Programs that only know folders can then use the cloud too.",
     "tasks": [
        ("@@MENU:view-mounts@@: mount lab-s3-crypt: at ~/cloud. Copy a file in, then look at the bucket in the MinIO console "
         "(http://192.168.123.12:9001 from your computer): only scrambled names.", "view-mounts", "mount:lab-s3"),
        ("Edit the mount and change its folder to ~/mnt/cloud. When asked, let it carry along anything that "
         "used the old folder.", "view-mounts", "mount:mnt/cloud")]},
    {"id": "zfs", "title": "ZFS: a mirrored pool from two blank disks", "where": "lab-main", "intro": 'ZFS is a way to store data that checks every block for damage and can keep two copies on two disks (a MIRROR) — if one disk dies, nothing is lost. A POOL is the set of disks; DATASETS are folders inside it with their own settings.',
     "tasks": [
        ("@@MENU:view-disks@@: find the three blank disks (serial lab-main-data1..3). Nothing to do yet — note "
         "their /dev/disk/by-id names. Tick this step.", "view-disks", ""),
        ("@@MENU:view-zfs@@: create a mirror pool 'tank' from data1 + data2 (by-id paths).", "view-zfs", "zpool:tank"),
        ("Add datasets tank/data and tank/photos (compression on), and put files in: "
         "sudo cp -r /usr/share/doc /tank/data/", "view-zfs", "zfs:tank/data")]},
    {"id": "snap", "title": "Snapshots: undo a deletion", "where": "lab-main", "intro": "A SNAPSHOT is a picture of a dataset at one moment. It takes no time and almost no space, and you can go back to it. It's not a backup (it's on the same disks), but it's the fastest undo there is.",
     "tasks": [
        ("@@MENU:view-zfs-snap@@: schedule snapshots of tank/data (hourly, keep 24) and take one now.", "view-zfs-snap",
         "snapsched"),
        ("Delete a folder in /tank/data, then get it back from the snapshot (browse it or roll back). Tick when "
         "it's back.", "view-zfs-snap", "")]},
    {"id": "usb", "title": "A pretend USB drive", "where": "lab-main", "intro": "A blank disk needs a FILESYSTEM (here ext4) before it can hold files, and a MOUNT POINT (a folder) where it appears. This is what you'd do with a real USB backup drive.",
     "tasks": [
        ("@@MENU:view-disks@@: format lab-main-data3 as ext4, label LABUSB, and mount it at /mnt/usb (by UUID, nofail — "
         "the app suggests both).", "view-disks", "ismount:/mnt/usb")]},
    {"id": "sync", "title": "Syncs: one-way and two-way", "where": "lab-main", "intro": "A SYNC makes one place look like another. One-way: changes go from A to B only. Two-way: changes on either side are copied to the other. Note that a sync copies deletions too — that's why it isn't a backup.",
     "tasks": [
        ("@@MENU:view-syncs@@: a one-way sync ~/Documents → lab-sftp:sync/docs (the lab made ~/Documents for you — put a file or two in it).", "view-syncs",
         "sync:lab-sftp"),
        ("A two-way sync (bisync) ~/shared ↔ lab-local:shared. Change a file on each side and run it.",
         "view-syncs", "bisync:lab-local")]},
    {"id": "syncthing", "title": "Syncthing: a folder that stays the same on two machines", "where": "lab-main ↔ lab-nas",
     "intro": "Syncthing keeps a folder the same on several devices, directly between them — no cloud in the middle. Each device has an ID; two devices trust each other once they know each other's ID.",
     "tasks": [
        ("@@MENU:view-syncthing@@ › ▶ Install & Start. It shows lab-main's device ID.", "view-syncthing",
         "stmain"),
        ("In the lab-nas terminal (it opened on your computer), install and start Syncthing there and let it trust "
         "lab-main:\n"
         "  sudo apt install -y syncthing\n"
         "  sudo loginctl enable-linger lab; systemctl --user enable --now syncthing; sleep 5\n"
         "  syncthing cli config devices add --device-id @@STID@@ --name lab-main\n"
         "  syncthing cli config devices @@STID@@ auto-accept-folders set true\n"
         "  syncthing cli show system | grep myID      ← lab-nas's ID, for the next step", "view-syncthing",
         "nas:syncthing cli show system >/dev/null"),
        ("➕ Share a Folder: ~/Sync with a new device — paste lab-nas's ID, name it lab-nas, keep versioning on.",
         "view-syncthing", "stshared"),
        ("Put a file in ~/Sync on lab-main — in a few seconds it's in ~/Sync on lab-nas (the terminal shows it).",
         "view-syncthing", "nas:test -n \"$(ls -A ~/Sync 2>/dev/null | grep -v '^\\.st')\""),
        ("Delete it on lab-nas (rm ~/Sync/…): it disappears on lab-main too — sync isn't backup. But versioning "
         "kept it: it's in ~/Sync/.stversions on lab-main. Tick when you've found it.", "view-syncthing", "")]},
    {"id": "desktop", "title": "A desktop computer joins (graphical)", "where": "lab-desktop — its screen opens by itself",
     "intro": 'Everything so far was done on a server. Here a normal desktop computer backs itself up to the NAS — what most people at home would do.',
     "tasks": [
        ("The lab-desktop window opened on your computer: an Xfce desktop, logged in as lab. Open the file manager, "
         "press Ctrl+L and type  sftp://lab@lab-nas/  — the NAS seen from a desktop (password  @@LABPW@@ ). "
         "Tick when you see its files.", "view-home", ""),
        ("On lab-desktop open a Terminal and run  ./backupmanager.py  (the normal version). @@MENU:view-remotes@@ › Remote Setup: "
         "an SFTP remote 'lab-sftp' to lab-nas. Then Home › 🚀 Set Up My First Backup: Documents → ☁️ lab-sftp. "
         "Run it — the lab-nas terminal shows it arrive in ~/backups.", "view-home", ""),
        ("Delete a file in ~/Documents on lab-desktop and get it back with 🔎 Find a File in Any Backup. Tick when "
         "it's back.", "view-home", "")]},
    {"id": "backup", "title": "Backups: restic to two places, borg over SSH", "where": "lab-main", "intro": 'A BACKUP keeps old versions: you can go back to how things were last week. restic and borg are two backup programs; a REPOSITORY is where one keeps its backups. Good practice: more than one place.',
     "tasks": [
        ("@@MENU:view-restic@@: back up /tank/data to /mnt/usb/restic.", "view-restic", "restic:/mnt/usb"),
        ("Add a second destination to it: lab-s3:backups/restic (🗂️ Destinations).", "view-restic",
         "restic:lab-s3"),
        ("Backup Now, then browse a snapshot and restore one file into a new folder.", "view-restic",
         "restic-ran"),
        ("@@MENU:view-borg@@: back up /etc to ssh://lab@lab-nas/home/lab/borg. Borg must be on both ends: the page "
         "offers to install it here, and on lab-nas run  sudo apt install -y borgbackup  (./lab-ssh.sh nas).",
         "view-borg", "borg:lab-nas"),
        ("Oops, a duplicate: make a second restic job of /tank/data to lab-sftp:restic-dup. Then @@MENU:view-doctor@@ › "
         "🔀 Merge All Duplicate Jobs — one job with all three destinations.", "view-doctor", "merged")]},
    {"id": "db", "title": "A database container with dumps", "where": "lab-main", "intro": "A database that's running can't simply be copied — the copy may be broken. A DUMP asks the database to write out a clean copy first; the backup then saves that.",
     "tasks": [
        ("@@MENU:view-docker@@ — say yes when it offers to install Docker and the module. Then in a shell: "
         "docker run -d --name labdb "
         "-e POSTGRES_PASSWORD=lab postgres:16", "view-docker", "docker:labdb"),
        ("Give the restic job a pre-step that dumps labdb (Enter on the job › ✏️ Edit › 🗄️ Pre-backup steps). Back up.", "view-restic",
         "dbdump"),
        ("Drop something (docker exec labdb psql -U postgres -c 'create table t(x int)' … then drop it) and "
         "restore it: Enter on labdb › 🗄 Restore a database dump. Tick when it's back.", "view-docker", ""),
        ("Many programs keep a SQLite file instead (Home Assistant, Vaultwarden…). Make one: sqlite3 "
         "/tank/data/app.db \"create table notes(t); insert into notes values('hi')\" — then Pre-steps › ➕ Dump "
         "SQLite… on /tank/data/app.db: a consistent copy even while a program writes to it.", "view-restic",
         "prestep:sqlite")]},
    {"id": "deploy", "title": "Deploy to a remote system: Btrfs on lab-nas", "where": "lab-main → lab-nas",
     "intro": 'backupmanager is one file: you can copy it to another machine and run it there. A job can be copied too, so the other machine backs up to the same places.',
     "tasks": [
        ("@@MENU:view-ssh@@ › 📁 File Copy: upload ~/backupmanager.py to lab-nas.", "view-ssh", "nasfile"),
        ("Open an interactive session to lab-nas and run ./backupmanager.py there: Btrfs › make a RAID1 "
         "filesystem from lab-nas-data1 + data2, mounted at /srv/backup (read the fstab line it writes).",
         "view-ssh", "nasbtrfs"),
        ("Copy a job to another computer: Enter on the restic job › 📤 Copy this job… → send it to lab-nas.",
         "view-restic", "nas:ls ~/backupmanager-job-*.json >/dev/null 2>&1"),
        ("On lab-nas (its backupmanager): @@MENU:view-cfgbak@@ › 📥 Import a Job. It uses the same repositories — "
         "nothing new is created. Tick when it's there.", "view-cfgbak", "")]},
    {"id": "replicate", "title": "Replication: a ready-to-use ZFS copy on lab-nas", "where": "lab-main → lab-nas",
     "intro": 'REPLICATION sends a ZFS dataset to another machine and keeps it up to date, sending only what changed. The copy there is ready to use straight away.',
     "tasks": [
        ("In the lab-nas terminal: a pool from its third blank disk, and permission for user lab to receive "
         "into it (no sudo needed for replication then):\n"
         "  sudo zpool create backup /dev/disk/by-id/virtio-lab-nas-data3\n"
         "  sudo zfs allow lab create,mount,receive,destroy,snapshot,hold,release backup",
         "view-servers", "nas:zpool list -H backup >/dev/null"),
        ("@@MENU:view-servers@@ › 🔁 ZFS Replication › ➕ New: tank/data → lab-nas, dataset backup/data, every "
         "15 minutes. Then ▶ Run it now: the first run sends everything.", "view-servers",
         "nas:zfs list -H backup/data >/dev/null"),
        ("Change some files in /tank/data and ▶ Run it again — only the change travels (watch the snapshots appear "
         "in the lab-nas terminal). Unlike a backup, the copy is ready to use: on lab-nas, sudo zfs mount "
         "backup/data; ls /backup/data. Tick when you've looked.", "view-servers", "")]},
    {"id": "restserver", "title": "Your own append-only backup server", "where": "lab-main → lab-nas", "intro": "An APPEND-ONLY backup server accepts new backups but refuses to delete old ones — so ransomware on lab-main, which has the password, still can't destroy them.",
     "tasks": [
        ("@@MENU:view-servers@@ › 🏠 Set Up a restic Server: on lab@lab-nas, data /srv/restic, port 8000, "
         "append-only, and add it to your restic job.", "view-servers", "restsrv"),
        ("Backup Now — the lab-nas terminal shows the repository fill up.", "view-restic",
         "nas:sudo -n ls /srv/restic/lab-main/snapshots 2>/dev/null | grep -q ."),
        ("Now be the ransomware: in a shell on lab-main, try to delete there —\n"
         "  set -a; . ~/.config/backupmanager/secrets/rest-lab-nas-8000.env; set +a\n"
         "  restic --password-file <the job's password file> forget --keep-last 1 --prune\n"
         "The server refuses. (The password file is listed under Enter on the job › 📄 What this made.) Tick when "
         "you've seen it refuse.", "view-restic", "")]},
    {"id": "move", "title": "Things move: drives and folders", "where": "lab-main", "intro": 'Drives get new mount points and folders get renamed. Here you see how backupmanager notices and follows them instead of quietly backing up nothing.',
     "tasks": [
        ("Unmount /mnt/usb and mount it at /mnt/usb2 instead, then run the restic job: the breadcrumbs notice "
         "and offer to follow it. Tick when the job works again.", "view-restic", ""),
        ("sudo zfs rename tank/photos tank/pictures, then @@MENU:view-doctor@@: let it find where it went. Tick "
         "when done.", "view-doctor", "")]},
    {"id": "secure", "title": "Security check and an undeletable copy", "where": "lab-main", "intro": "A quick check of the usual weak spots (file permissions, passwords lying around), and a cloud copy that can't be deleted for a set time — not even by you.",
     "tasks": [
        ("@@MENU:view-seccheck@@: 🔧 Fix the Simple Ones.", "view-seccheck", "secsimple"),
        ("Try what's too strict for everyday use — safely, here: add lab-s3:locked/restic as a destination and "
         "mark it append-only (@@MENU:view-ransom@@ › Make a Cloud Copy Undeletable).", "view-ransom",
         "appendonly")]},
    {"id": "cfgbak", "title": "Back up backupmanager itself", "where": "lab-main", "intro": 'If lab-main dies, you need its settings back too — the jobs, the remotes, the passwords. Back them up somewhere else, and keep the passwords on paper.',
     "tasks": [
        ("@@MENU:view-cfgbak@@: schedule one to lab-sftp: — somewhere that isn't lab-main.", "view-cfgbak", "cfgbak"),
        ("@@MENU:view-recovery@@ › 🧾 make the disaster-recovery sheet. Copy the repository passwords to your own "
         "computer (they're under ~/.config/backupmanager).", "view-recovery", "drsheet"),
        ("🔑 @@MENU:view-recovery@@ › Printable Password Page — the other half of the sheet. Look at it, then let it "
         "delete the file.", "view-recovery", "pwpage")]},
    {"id": "faults", "title": "When things break: failures and the alerts they send", "where": "lab-main",
     "intro": 'Here you break things on purpose (💥 in the guide panel) and see what notices: the alerts, the health checks, ZFS repairing itself. Every 💥 has an Undo.',
     "tasks": [
        ("@@MENU:view-notify@@ › ⚙️ Configure: ntfy URL http://lab-cloud:8080/lab-alerts — the lab's alert inbox. "
         "Open http://192.168.123.12:8080/lab-alerts in a browser on your computer, then 🧪 Send Test.",
         "view-notify", "ntfy"),
        ("@@MENU:view-osalerts@@: turn them on (every 5 min), with the ZFS and disk-full checks.",
         "view-osalerts", "osalerts"),
        ("💥 (in this panel) › Pull out the USB drive. Run the restic job: it refuses to back up to a missing drive "
         "and the alert lands in the inbox. Then 💥 › Undo.", "view-restic", ""),
        ("💥 › A disk of the ZFS mirror dies. Within 5 minutes the inbox gets 'ZFS pool problem'; @@MENU:view-diskhealth@@ shows "
         "tank DEGRADED — and the data is all still there. Undo, and watch the pool resilver.", "view-diskhealth", ""),
        ("💥 › Silent corruption — nothing notices. @@MENU:view-diskhealth@@ › scrub tank: ZFS finds the damaged blocks and "
         "repairs them from the other half. (This is what a monthly scrub is for.)", "view-diskhealth", ""),
        ("💥 › The cloud goes offline, then Backup Now: the USB copy succeeds, lab-s3 fails, and the alert says "
         "which. Look at the Mounts page too. Undo.", "view-restic", ""),
        ("💥 › The USB drive fills up. Back up: 'no space left', and OS Error Alerts warn about the full disk. "
         "@@MENU:view-recovery@@ › 💾 When Do the Destinations Fill Up? shows it too. Undo.", "view-restic", ""),
        ("A NAS that sleeps: Pre-steps › ⏰ Wake a sleeping NAS first: lab-nas, MAC 52:54:00:b4:7a:0b. Then 💥 › "
         "lab-nas goes offline and Backup Now: it sends the wake-up, waits, and reports that lab-nas didn't come "
         "up. Undo.", "view-restic", "prestep:wake"),
        ("📈 @@MENU:view-notify@@ › ⚙️ Configure: turn on Prometheus metrics, then look at the file it writes "
         "(cat ~/.local/share/backupmanager/backupmanager.prom) — what a monitoring dashboard would read.",
         "view-notify", "prom"),
        ("Watch things like Uptime Kuma would: @@MENU:view-uptime@@ › ➕ Add a Monitor — a web page, "
         "http://lab-cloud:9000/minio/health/live, alert after 1 minute; and 🔍 Find Containers & VMs → watch labdb.",
         "view-uptime", "monitor:lab-cloud"),
        ("💥 › The cloud goes offline: about a minute later the inbox gets '🔴 … is down'. docker stop labdb does "
         "the same for the container. Undo / docker start labdb — and '🟢 … is back after …' arrives.",
         "view-uptime", ""),
        ("@@MENU:view-uptime@@ › ✅ What's Checked: untick labdb (paused, no alerts), then 📄 Health Report › Show "
         "it — monitors, backups and space in one text. Tick labdb again.", "view-uptime", ""),
        ("💥 › 🔒 Ransomware strikes /tank/data. Back up the tank job: a '🧐 Unusual backup' alert arrives (far more "
         "changed files than usual). 🔍 What changed between two backups shows the damage; ♻️ Restore the snapshot "
         "from before into a new folder and check the files are back.", "view-restic", ""),
        ("@@MENU:view-uptime@@ › 🌐 Status Web Page: it lists the ports in use here and suggests a free one. Type 22 "
         "(sshd listens there) and Save: it's refused, with the reason and a free port to use instead.",
         "view-uptime", ""),
        ("@@MENU:view-uptime@@ › 🌐 Status Web Page: switch it on (only this computer), then in a terminal: "
         "curl -u status:@@LABPW@@ http://localhost:8787/api/status — the JSON n8n or Home Assistant would read.",
         "view-uptime", "statusweb"),
        ("Apprise reaches 100+ services with one setting. Try it with the lab's inbox: Apprise URL  "
         "ntfy://lab-cloud:8080/lab-alerts  then 🧪 Send Test.", "view-notify", "apprise")]},
    {"id": "dr", "title": "Full disaster recovery", "where": "your computer → lab-main", "intro": 'The real test: lab-main is wiped, as if the disk died or it was stolen. You rebuild it from the backups, with only the recovery sheet and the passwords.',
     "tasks": [
        ("On YOUR computer, in the lab folder: ./lab-snapshot.sh before-dr", "view-home", ""),
        ("Good to know (on YOUR computer, not in the lab): @@MENU:view-rehearsal@@ does this for real — it rebuilds "
         "your own setup from your own backups in a sandbox VM cut off from your network, and checks that it works.",
         "view-home", ""),
        ("./lab-rebuild.sh main — lab-main is wiped, its disks too: a dead computer. (This window closes.)",
         "view-home", ""),
        ("On the fresh lab-main (🖥 Open lab-main), with only the recovery sheet and the passwords: restore the "
         "config backup, recreate the pool, restore the data, check that the jobs run. How long did it take — "
         "and what was missing from the sheet?", "view-cfgbak", "")]},
    {"id": "uninstall", "title": "Leave no trace: a clean uninstall", "where": "lab-main", "intro": 'backupmanager writes plain scripts, timers and cron lines. Removing it removes those — but never your backups.',
     "tasks": [
        ("@@MENU:view-updates@@ › 🧹 Uninstall…: read the script it shows, then run it (keep the settings). Every timer, script "
         "and cron line it made is gone; systemctl --user list-timers shows nothing of it.", "view-updates",
         "uninstalled"),
        ("Check that nothing you need went with it: the backups in lab-s3 and on lab-nas are all there (rclone ls "
         "lab-s3:backups | head). Start backupmanager-lab again — your jobs are still listed; saving one brings its "
         "files back. Tick when you've checked.", "view-home", "")]},
    {"id": "down", "title": "Clean up", "where": "your computer", "intro": 'Remove the lab VMs and their disks from your computer.',
     "tasks": [
        ("On your computer: 🧪 Practice Lab › 🧹 Remove the Lab (or ./lab-down.sh).", "view-home", "")]},
]
for _e in LAB_EXERCISES:
    _e["steps"] = "\n".join(f"• {t[0]}" for t in _e["tasks"]).replace("@@LABPW@@", LAB_PASSWORD) \
        .replace("@@STID@@", "<lab-main's Syncthing ID>")


LAB_NTFY_VERSION = "2.11.0"
LAB_NTFY_URL = "http://192.168.123.12:8080/lab-alerts"

# Simulated failures on lab-main (backupmanager-lab only). Every one is undone by "heal".
LAB_FAULTS = [
    ("usb-pull", "🔌 Pull out the USB drive", "lab-main-data3 disappears from the system, as if unplugged "
     "(the virtio device is unbound). Backups to /mnt/usb should refuse — the breadcrumbs notice."),
    ("disk-fail", "💀 A disk of the ZFS mirror dies", "lab-main-data2 vanishes: the pool 'tank' goes DEGRADED but "
     "keeps working on the other half. OS Error Alerts and Disk Health report it."),
    ("corrupt", "☢️ Silent corruption on a mirror disk", "64 MB of random data is written into the middle of "
     "lab-main-data2 (bit rot). Nothing notices — until a scrub finds and repairs it from the other half."),
    ("cloud-down", "☁️ The cloud goes offline", "lab-main can't reach MinIO (port 9000 on lab-cloud is blocked). "
     "Mounts hang or fail, the lab-s3 destination fails, overdue alerts follow. (Alerts on lab-cloud still work.)"),
    ("nas-down", "🖥 lab-nas goes offline", "Everything to lab-nas is blocked: SFTP syncs, borg over SSH and the "
     "config backup fail."),
    ("disk-full", "🧱 The USB drive fills up", "/mnt/usb is filled to the last megabyte. The next backup there fails "
     "with 'no space left'; OS Error Alerts warn about the full disk."),
    ("ransom", "🔒 Ransomware strikes /tank/data", "Every file in /tank/data is overwritten with random bytes and "
     "renamed *.locked, plus a ransom note — like the real thing. The next backup is 🧐 unusual (far more changed "
     "files and data): an alert says so. 🩹 Undo can't reverse it — restoring from a backup is the exercise."),
    ("heal", "🩹 Undo every simulated failure", "Plugs the disks back in, unblocks lab-cloud and lab-nas, deletes the "
     "fill file, brings the pool back (zpool online + clear) and mounts everything in fstab again."),
]

LAB_FAULT_SH = r'''#!/usr/bin/env bash
# backupmanager-lab: simulated failures on lab-main. Usage: lab-fault ACTION  (see LAB_FAULTS)
set -uo pipefail
[[ -f /etc/backupmanager-lab && "$(hostname)" == lab-main ]] || { echo "Only on the practice lab's lab-main."; exit 2; }
STATE=/run/bmlab-faults; mkdir -p "$STATE"
devof() {   # virtio device + block name of a lab disk, by serial
    for b in /sys/block/vd*; do
        [[ "$(cat "$b/serial" 2>/dev/null)" == "$1" ]] || continue
        echo "$(basename "$(readlink -f "$b/device")") $(basename "$b")"; return 0
    done; return 1
}
pull() {
    local s=$1 dv blk; read -r dv blk < <(devof "$s") || { echo "$s is already gone."; return 0; }
    { echo "$dv"; lsblk -nro MOUNTPOINT "/dev/$blk" | grep -v '^$'; } > "$STATE/unbound-$s"
    sync; echo "$dv" > /sys/bus/virtio/drivers/virtio_blk/unbind && echo "$s (/dev/$blk) pulled out."
}
block() { iptables -I OUTPUT -d "$1" $2 -m comment --comment bmlab -j REJECT && echo "$1 ${2:-} blocked."; }
case "${1:-}" in
    usb-pull)  pull lab-main-data3 ;;
    disk-fail) pull lab-main-data2 ;;
    corrupt)
        d=/dev/disk/by-id/virtio-lab-main-data2
        [[ -e $d ]] || { echo "lab-main-data2 isn't there (heal first)."; exit 1; }
        dd if=/dev/urandom of="$d" bs=1M seek=256 count=64 conv=notrunc,fsync status=none && \
            echo "64 MB of garbage written into lab-main-data2. Run a scrub to see ZFS find and fix it." ;;
    cloud-down) block 192.168.123.12 "-p tcp --dport 9000" ;;
    nas-down)   block 192.168.123.11 "" ;;
    disk-full)
        mountpoint -q /mnt/usb || { echo "/mnt/usb isn't mounted."; exit 1; }
        fallocate -l "$(( $(df -B1 --output=avail /mnt/usb | tail -1) - 1048576 ))" /mnt/usb/.bmlab-fill 2>/dev/null || \
            dd if=/dev/zero of=/mnt/usb/.bmlab-fill bs=1M status=none
        df -h /mnt/usb | tail -1 ;;
    heal)
        for f in "$STATE"/unbound-*; do
            [[ -f $f ]] || continue
            tail -n +2 "$f" | while read -r m; do umount -l "$m" 2>/dev/null; done   # the stale mount of the 'yanked' drive
            head -1 "$f" > /sys/bus/virtio/drivers/virtio_blk/bind 2>/dev/null; rm -f "$f"
            echo "${f##*/unbound-} plugged back in."
        done
        while iptables -S OUTPUT | grep -q 'bmlab'; do
            iptables -S OUTPUT | grep bmlab | head -1 | sed 's/^-A/-D/' | xargs iptables
        done; echo "lab-cloud and lab-nas reachable again."
        rm -f /mnt/usb/.bmlab-fill
        sleep 2; udevadm settle
        if command -v zpool >/dev/null && zpool list tank >/dev/null 2>&1; then
            zpool online tank /dev/disk/by-id/virtio-lab-main-data2 2>/dev/null
            zpool clear tank; zpool status -x tank
        fi
        mount -a 2>/dev/null; echo "Done." ;;
    ransom)
        [[ -d /tank/data ]] || { echo "/tank/data isn't there."; exit 1; }
        n=0
        while IFS= read -r -d '' f; do
            sz=$(stat -c %s "$f"); head -c "$(( sz > 0 ? sz : 16 ))" /dev/urandom > "$f.locked" && rm -f "$f"; n=$((n+1))
        done < <(find /tank/data -type f ! -name '*.locked' ! -name 'READ_ME_TO_RESTORE.txt' -print0)
        echo "Your files are encrypted. (Practice lab — restore them from a backup.)" > /tank/data/READ_ME_TO_RESTORE.txt
        echo "$n files 'encrypted' in /tank/data. Back up now to see the 🧐 unusual-backup alert, then restore." ;;
    status)
        ls "$STATE" 2>/dev/null | sed 's/^unbound-/pulled out: /'
        iptables -S OUTPUT | grep bmlab | sed 's/^/blocked: /'
        [[ -f /mnt/usb/.bmlab-fill ]] && echo "USB drive filled up" ;;
    *) echo "usage: lab-fault usb-pull|disk-fail|corrupt|cloud-down|nas-down|disk-full|ransom|heal|status"; exit 1 ;;
esac
'''


def lab_fault_run(action: str) -> tuple[bool, str]:
    """Run a simulated failure on lab-main. Refuses anywhere else (lab mode, VM + marker, host name)."""
    ok, why = lab_env_ok()
    if not (LAB_MODE and ok and socket.gethostname().split(".")[0] == "lab-main"):
        return False, f"Simulated failures only run in backupmanager-lab on lab-main ({why})."
    if action not in {a for a, _t, _d in LAB_FAULTS} | {"status"}:
        return False, f"Unknown failure: {action}"
    try:
        r = subprocess.run(["sudo", "-n", "bash", "-c", LAB_FAULT_SH, "lab-fault", action], capture_output=True,
                           text=True, timeout=120)
        return r.returncode == 0, (r.stdout + r.stderr).strip() or "Done."
    except (OSError, subprocess.TimeoutExpired) as e:
        return False, str(e)



LAB_PROGRESS = CONFIG_DIR / "lab-progress.json"    # written by backupmanager-lab on lab-main, read by lab-guide.py

# Extra windows per exercise, opened on YOUR computer by lab-guide.py and closed when you move on:
# terminals: (lab VM, command shown in it — Ctrl+C gives a normal shell), gui: the desktop VM's screen
LAB_PHASE_WINDOWS: dict[str, dict] = {
    "ssh": {"terminals": [("nas", "echo 'This is lab-nas. Your key from lab-main appears here when you set it up:'; "
                                  "watch -n2 cat ~/.ssh/authorized_keys")]},
    "rclone": {"terminals": [("nas", "echo 'lab-nas: files written through the lab-sftp remote show up here'; "
                                     "watch -n3 'ls -la ~'")]},
    "sync": {"terminals": [("nas", "watch -n2 'tree -a -L 3 ~/sync 2>/dev/null || echo waiting for the first sync…'")]},
    "desktop": {"gui": True, "terminals": [("nas", "watch -n3 'tree -L 2 ~/backups 2>/dev/null || "
                                                   "echo waiting for the desktop backup…'")]},
    "backup": {"terminals": [("nas", "watch -n5 'du -sh ~/borg 2>/dev/null || echo no borg repository yet'")]},
    "deploy": {"terminals": [("nas", "echo 'lab-nas — its blank disks:'; lsblk -o NAME,SIZE,SERIAL,FSTYPE,MOUNTPOINT")]},
    "syncthing": {"terminals": [("nas", "echo 'lab-nas — type the Syncthing commands from the instructions here "
                                        "(Ctrl+C stops the file watch below first).'; watch -n3 'ls -la ~/Sync 2>/dev/null "
                                        "|| echo no ~/Sync here yet'")]},
    "replicate": {"terminals": [("nas", "echo 'lab-nas — make the pool here first (Ctrl+C, then the commands), "
                                        "then watch the replicas arrive:'; watch -n3 'zfs list -t all -r backup "
                                        "2>/dev/null || echo no pool named backup yet'")]},
    "restserver": {"terminals": [("nas", "watch -n3 'sudo du -sh /srv/restic/* 2>/dev/null || "
                                         "echo waiting for the first backup to the rest-server…'")]},
    "faults": {"terminals": [("main", "echo 'lab-main — pool and drives, live:'; "
                                      "watch -n3 'zpool status -x; echo; lsblk -o NAME,SIZE,SERIAL,MOUNTPOINT'")]},
}

LAB_TERM_SRC = r'''
def term_cmd(title, argv):
    """A new terminal window running argv (None if there's no graphical session or no terminal program)."""
    import os, shutil
    if not (os.environ.get("DISPLAY") or os.environ.get("WAYLAND_DISPLAY")):
        return None
    de = (os.environ.get("XDG_CURRENT_DESKTOP") or "").lower()
    order = ["kitty", "alacritty", "foot", "wezterm", "konsole", "xfce4-terminal", "mate-terminal",
             "gnome-terminal", "xterm", "x-terminal-emulator"]
    for want, first in (("gnome", "gnome-terminal"), ("kde", "konsole"), ("xfce", "xfce4-terminal"),
                        ("mate", "mate-terminal")):
        if want in de:
            order.remove(first)
            order.insert(0, first)
    t = {"kitty": ["kitty", "--title", title], "alacritty": ["alacritty", "--title", title, "-e"],
         "foot": ["foot", "--title", title], "wezterm": ["wezterm", "start", "--"],
         "konsole": ["konsole", "-p", "tabtitle=" + title, "-e"],
         "xfce4-terminal": ["xfce4-terminal", "--disable-server", "--title=" + title, "-x"],
         "mate-terminal": ["mate-terminal", "--disable-factory", "--title=" + title, "-x"],
         "gnome-terminal": ["gnome-terminal", "--wait", "--title=" + title, "--"],
         "xterm": ["xterm", "-T", title, "-e"], "x-terminal-emulator": ["x-terminal-emulator", "-T", title, "-e"]}
    for name in order:
        if shutil.which(name):
            return t[name] + list(argv)
    return None
'''
exec(LAB_TERM_SRC)   # defines term_cmd() here too (the same code goes into lab-guide.py)


def lab_guide_py() -> str:
    ips = {n: f"{LAB_NET}.{ip}" for n, ip, _d in LAB_ALL_VMS}
    return ('#!/usr/bin/env python3\n'
            '"""backupmanager practice lab — the instructions window.\n\n'
            'Runs on YOUR computer next to the lab. It follows backupmanager-lab on lab-main, shows the current step,\n'
            'and opens (and closes again) the extra windows a phase needs: SSH terminals to the other lab VMs and the\n'
            'desktop VM\'s screen. Ctrl+C closes it and every window it opened."""\n'
            'import json, os, shutil, signal, subprocess, sys, textwrap, time\n'
            + LAB_TERM_SRC + '\n'
            f'IPS = {json.dumps(ips)}\n'
            f'PROGRESS = "~/.config/backupmanager/{LAB_PROGRESS.name}"\n' + r'''
HERE = os.path.dirname(os.path.abspath(__file__))
SSH = ["ssh", "-i", os.path.join(HERE, "id_lab"), "-o", "UserKnownHostsFile=" + os.path.join(HERE, "known_hosts"),
       "-o", "StrictHostKeyChecking=accept-new", "-o", "ConnectTimeout=5"]
windows = {}     # key -> Popen


def fetch():
    try:
        r = subprocess.run(SSH + ["-o", "BatchMode=yes", "lab@" + IPS["main"], "cat " + PROGRESS],
                           capture_output=True, text=True, timeout=20)
        return json.loads(r.stdout) if r.returncode == 0 and r.stdout.strip() else None
    except (OSError, subprocess.TimeoutExpired, ValueError):
        return None


def close(key):
    p = windows.pop(key, None)
    if p and p.poll() is None:
        try:
            os.killpg(p.pid, signal.SIGTERM)
        except OSError:
            pass


def open_window(key, argv):
    try:
        windows[key] = subprocess.Popen(argv, start_new_session=True, stdout=subprocess.DEVNULL,
                                        stderr=subprocess.DEVNULL)
    except OSError:
        pass


def sync_windows(p, notes):
    want = {}
    for host, cmd in p.get("terminals") or []:
        if host not in IPS:
            continue
        argv = term_cmd("lab-" + host + " (lab guide)", SSH + ["-t", "lab@" + IPS[host],
                                                                (cmd + "; " if cmd else "") + "exec bash -l"])
        if argv is None:
            notes.append("In another terminal:  " + os.path.join(HERE, "lab-ssh.sh") + " " + host)
            continue
        want["ssh:" + host + ":" + cmd] = argv
    if p.get("gui"):
        if shutil.which("virt-viewer") and (os.environ.get("DISPLAY") or os.environ.get("WAYLAND_DISPLAY")):
            subprocess.run(["virsh", "-c", "qemu:///system", "start", "lab-desktop"], capture_output=True)
            want["gui"] = ["virt-viewer", "-c", "qemu:///system", "--wait", "--reconnect", "lab-desktop"]
        else:
            notes.append("The desktop VM: open it with  virt-viewer -c qemu:///system lab-desktop  "
                         "(or virt-manager)")
    for key in list(windows):          # this phase is over: close what it opened
        if key not in want:
            close(key)
    for key, argv in want.items():     # (a window you closed yourself stays closed until the next phase)
        if key not in windows:
            open_window(key, argv)


def draw(p, notes):
    w = max(40, shutil.get_terminal_size().columns - 2)
    out = ["\033[2J\033[H"]
    if not p:
        out.append("🧪 backupmanager practice lab\n\nWaiting for backupmanager-lab on lab-main…\n"
                   "(start it with 🖥 Open lab-main, or ./lab-ssh.sh main backupmanager-lab)")
    else:
        out.append("\033[1m🧪 Lab %d/%d: %s\033[0m\n" % (p["pos"] + 1, p["total"], p["title"]))
        out.append("\033[2m%s\033[0m\n\n" % p.get("where", ""))
        if p.get("intro"):
            out.append("%s\n\n" % p["intro"])
        for st in p.get("steps", []):
            mark = "✅" if st["done"] else ("👉" if st["current"] else "⬜")
            body = textwrap.fill(st["text"], w - 4, subsequent_indent="    ")
            out.append(("\033[1m" if st["current"] else "") + mark + " " + body + "\033[0m\n\n")
        if p.get("finished"):
            out.append("\033[32mThis exercise is finished — ▶▶ in backupmanager-lab for the next one.\033[0m\n\n")
        opened = [k.split(":")[1] for k in windows if k.startswith("ssh:")] + (["desktop screen"] if "gui" in windows else [])
        if opened:
            out.append("\033[2mOpen for this exercise: " + ", ".join("lab-" + o if o != "desktop screen" else o
                                                                     for o in opened) + " — closed when you move on.\033[0m\n")
    for n in notes:
        out.append("\n" + textwrap.fill(n, w) + "\n")
    out.append("\n\033[2mCtrl+C closes this window and the ones it opened.\033[0m")
    sys.stdout.write("".join(out))
    sys.stdout.flush()


def main():
    last = None
    try:
        while True:
            p = fetch()
            notes = []
            if p:
                sync_windows(p, notes)
            key = json.dumps(p, sort_keys=True) + "|".join(notes) + str(sorted(windows))
            if key != last:
                draw(p, notes)
                last = key
            time.sleep(2)
    except KeyboardInterrupt:
        pass
    finally:
        for k in list(windows):
            close(k)


if __name__ == "__main__":
    main()
''')


_LAB_STID = {"id": ""}   # lab-main's Syncthing device ID, once it's running (filled in by the guide's checks)


def lab_text(text: str) -> str:
    """A step's text with the menu paths of today's menu, the lab password (a throw-away lab password, shown on
    purpose) and lab-main's Syncthing ID filled in."""
    text = menu_paths_in(text)
    return (text.replace("@@LABPW@@", lab_password() or "(in the lab folder on your computer: lab-password)")
            .replace("@@STID@@", _LAB_STID["id"] or "<lab-main's ID — ▶ Install & Start Syncthing first>"))


def lab_has_desktop() -> bool:
    try:
        return "desktop=1" in LAB_MARKER.read_text()
    except OSError:
        return False



def lab_check(cid: str, state: dict) -> bool:
    """Has this lab step been done? (Only reads — never changes anything.)"""
    def ssh_ok(host: str, cmd: str = "true") -> bool:
        return _run_quiet(["ssh", "-o", "BatchMode=yes", "-o", "ConnectTimeout=4", "-o",
                           "StrictHostKeyChecking=accept-new", f"lab@{host}", cmd], timeout=15)[0] == 0
    kind, _s, arg = cid.partition(":")
    try:
        if kind == "started":
            return True
        if kind == "ssh":
            return ssh_ok(arg)
        if kind == "remote":
            return arg in {r["name"].rstrip(":") for r in get_rclone_remotes_detailed()}
        if kind == "crypt":
            return any(t.startswith(arg + ":") for t in crypt_wrappers().values())
        if kind == "sftp":     # an SFTP remote to this lab VM, whatever it was named
            ip = f"{LAB_NET}.{dict((n, i) for n, i, _d in LAB_ALL_VMS).get(arg.removeprefix('lab-'), '')}"
            return any(c.get("type") == "sftp" and c.get("host") in (arg, ip) for c in rclone_config_dump().values())
        if kind == "mount":
            return any(arg in (m.get("remote", "") + " " + m.get("mount_point", "")) for m in state.get("mounts", []))
        if kind == "zpool":
            return arg in _run_quiet(["zpool", "list", "-H", "-o", "name"], timeout=15)[1].split()
        if kind == "zfs":
            return _run_quiet(["zfs", "list", "-H", arg], timeout=15)[0] == 0
        if kind == "snapsched":
            return bool(state.get("snapshot_jobs"))
        if kind == "ismount":
            return os.path.ismount(arg)
        if kind in ("sync", "bisync"):
            return any(any(arg in d for d in sync_dests(j)) and (kind == "sync" or j.get("mode") == "bisync")
                       for j in state.get("syncs", []))
        if kind == "restic":
            return any(any(arg in r["repo"] for r in restic_repos(j)) for j in state.get("restic_jobs", []))
        if kind == "restic-ran":
            return any(last_backup_results("restic", j)["last_success"] for j in state.get("restic_jobs", []))
        if kind == "borg":
            return any(j.get("engine") == "borg" and arg in j.get("repo", "") for j in state.get("backup_jobs", []))
        if kind == "docker":
            return arg in _run_quiet(["docker", "ps", "--format", "{{.Names}}"], timeout=15)[1].split()
        if kind == "dbdump":
            return bool(db_dump_steps(state))
        if kind == "nasfile":
            return ssh_ok("lab-nas", "test -f ~/backupmanager.py")
        if kind == "nasbtrfs":
            return ssh_ok("lab-nas", "findmnt -n -t btrfs /srv/backup >/dev/null")
        if kind == "secsimple":
            return not any(r["action"].split(":")[0] in SEC_SAFE_ACTIONS for r in sec_checks(state))
        if kind == "appendonly":
            return any(r.get("append_only") for j in state.get("restic_jobs", []) for r in restic_repos(j))
        if kind == "cfgbak":
            return bool(state.get("cfgbak_jobs"))
        if kind == "nas":
            return ssh_ok("lab-nas", arg)
        if kind == "stmain":
            return bool(syncthing_status().get("id"))
        if kind == "stshared":
            st = syncthing_status()
            return any(any(d.get("deviceID") != st["id"] for d in f.get("devices") or []) for f in st["folders"])
        if kind == "restsrv":
            return bool(state.get("rest_servers"))
        if kind == "merged":
            tank = [j for j in state.get("restic_jobs", []) if any("/tank/data" in x for x in job_sources(j))]
            return len(tank) == 1 and len(restic_repos(tank[0])) >= 3
        if kind == "prestep":
            return any(st.get("type") == arg for _k, j in all_jobs(state) for st in j.get("pre_steps") or [])
        if kind == "monitor":
            return any(arg in m.get("target", "") for m in state.get("monitors", []))
        if kind == "prom":
            return Path(os.path.expanduser(notify_cfg(state).get("prom_path") or str(PROM_FILE))).exists()
        if kind == "apprise":
            return bool(notify_secrets().get("apprise_urls"))
        if kind == "statusweb":
            return bool(status_cfg(state)["enabled"])
        if kind == "pwpage":
            return bool(state.get("pw_page_made"))
        if kind == "uninstalled":
            return not uninstall_plan(state)["user_units"]
        if kind == "ntfy":
            return any(h in notify_cfg(state).get("ntfy_url", "") for h in ("lab-cloud", "192.168.123.12"))
        if kind == "osalerts":
            return bool(os_alerts_settings(state).get("enabled"))
        if kind == "drsheet":
            return bool(list(Path.home().glob("backupmanager-recovery-sheet-*.html")))
    except Exception:  # noqa: BLE001
        return False
    return False


def lab_readme(distro: str = "ubuntu") -> str:
    pk = " ".join(LAB_PACKAGES[distro])
    ex = "\n\n".join(f"### {i + 1}. {e['title']}  _( {e['where']} )_\n\n" +
                     (f"_{e['intro']}_\n\n" if e.get("intro") else "") + menu_paths_in(e["steps"])
                     for i, e in enumerate(LAB_EXERCISES))
    return f"""# backupmanager practice lab

Three throw-away virtual machines to learn on — nothing here touches your real computer's disks, cloud
accounts or backups.

| VM | address | extra blank disks | for |
|---|---|---|---|
| lab-main | {LAB_NET}.10 | 3 | the 'new computer' you set up from scratch (ZFS mirror + a pretend USB drive) |
| lab-nas | {LAB_NET}.11 | 2 | a second computer: SSH, Btrfs RAID1, borg and SFTP target |
| lab-desktop (optional) | {LAB_NET}.13 | – | a graphical client computer (Xfce); its screen opens in its exercise |
| lab-cloud | {LAB_NET}.12 | 1 | the pretend cloud: MinIO (S3), buckets `backups` and `locked` (Object Lock); and the alert inbox (ntfy, http://{LAB_NET}.12:8080/lab-alerts) |

User `lab` on every VM. One simple password for everything in the lab: the one in `lab-password` (`backuplab123` for labs built from 2026.12.07 on). The SSH key is in `id_lab`.

## Prerequisites (libvirt / KVM)

- Debian / Ubuntu: `sudo apt install qemu-system-x86 qemu-utils libvirt-daemon-system virtinst`
- Fedora: `sudo dnf install @virtualization`
- Arch: `sudo pacman -S qemu-full libvirt virt-install dnsmasq` then `sudo systemctl enable --now libvirtd`
- Then: `sudo usermod -aG libvirt $USER`, log out and back in.
- About 8 GB RAM free (3 × 2 GB) and 40 GB disk (the disks are thin — they grow as used).

## Build, use, remove

    ./lab-up.sh            # builds the lab (downloads the image once); safe to run again
    ./lab-ssh.sh main      # log in (also: nas, cloud)
    ./lab-snapshot.sh NAME # snapshot all three; --revert NAME, --list
    ./lab-rebuild.sh main  # wipe one VM back to blank (the disaster drill)
    ./lab-down.sh          # remove everything (--all: also the downloaded image)
    python3 lab-guide.py   # the instructions window (🖥 Open lab-main starts it for you)

`lab-guide.py` runs on your computer next to the lab: it shows the step you're on in backupmanager-lab, and opens
the windows each phase needs — a terminal on lab-nas while you set up SSH, SFTP, syncs and backups to it, the
desktop VM's screen for the desktop exercise — and closes them again when you move on.

## Without libvirt (VirtualBox, Proxmox, VMware, Hyper-V, UTM…)

1. Make a private network (VirtualBox: NAT Network; Proxmox: a Linux bridge with NAT) and give the VMs the
   addresses above (static, or DHCP reservations).
2. Create three VMs from the {LAB_IMAGES[distro][0]} server installer: 2 vCPU, 2 GB RAM, a 20 GB system disk,
   plus 3 / 2 / 1 extra 5 GB blank disks as in the table. Create the user `lab` with sudo and SSH enabled.
3. On lab-main and lab-nas: `sudo apt install {pk}` and add the three addresses to /etc/hosts.
4. On lab-cloud, install MinIO — the steps are in `user-data-cloud.yaml` (the `runcmd` part, run them with
   sudo; put the `write_files` contents in place first).
5. Copy backupmanager.py to lab-main, and mark the three VMs as lab VMs — the guided version refuses to start
   anywhere else:
       echo lab-main | sudo tee /etc/backupmanager-lab      (lab-nas / lab-cloud on the others)
       printf '#!/bin/sh\nexec "$HOME/backupmanager.py" --lab "$@"\n' | sudo tee /usr/local/bin/backupmanager-lab
       sudo chmod 755 /usr/local/bin/backupmanager-lab
   Then start it on lab-main with `backupmanager-lab`. Take a VM snapshot of all three before the
   disaster-recovery exercise.

The cloud-init files (`user-data-*.yaml`) are the exact recipe — they're readable on their own.

## Exercises

On lab-main, run **`backupmanager-lab`** — the guided version of backupmanager (the same program, started
with `--lab`). A panel on the right walks you through these steps one by one, takes you to the right page,
and ticks steps off by checking that they're really done. It shows only the pages the exercises use, and it
refuses to start anywhere but a practice-lab VM (a virtual machine with /etc/backupmanager-lab), so nothing
it teaches — formatting disks, building pools, wiping a machine — can reach a real computer.

{ex}
"""


class _ModuleAppMethods:     # (methods of BackupManagerApp — copied onto it when the module loads)
    # ----- 🧪 practice lab -----
    def _lab_dir(self) -> Path:
        return Path(os.path.expanduser((self.state.get("lab") or {}).get("dir") or str(LAB_DIR_DEFAULT)))

    def _lab_show(self) -> None:
        done = set(self.state.get("lab_done") or [])
        try:
            t = self.query_one("#lab-table", DataTable)
        except Exception:
            return
        t.clear()
        for i, e in enumerate(LAB_EXERCISES):
            t.add_row("✅" if e["id"] in done else "⬜", str(i + 1), e["title"], e["where"])
        d = self._lab_dir()
        built = (d / "lab-up.sh").exists()
        try:
            self.query_one("#lab-summary", Label).update(
                (f"Lab folder: {d}" if built else "No lab folder yet — 🏗 Create the Lab first.") +
                f"   ·   {len(done & {e['id'] for e in LAB_EXERCISES})} of {len(LAB_EXERCISES)} exercises done")
        except Exception:
            pass

    def _lab_create(self, build_after: bool = False) -> None:
        virt = all(shutil.which(t) for t in ("virsh", "virt-install", "qemu-img"))
        cur = self.state.get("lab") or {}
        fields = [
            {"kind": "note", "value": "Writes plain scripts into a folder: they build 3 throw-away VMs with libvirt/KVM "
                                      "(lab-main, lab-nas, lab-cloud with MinIO as a pretend S3 cloud), each with "
                                      "blank extra disks. Nothing on this computer's disks or cloud accounts is used. "
                                      + ("" if virt else "\n[yellow]libvirt isn't installed here — the folder's "
                                                         "README-LAB.md has the install line, and steps for "
                                                         "VirtualBox / Proxmox / others.[/yellow]")},
            {"kind": "input", "id": "dir", "label": "Lab folder:", "value": cur.get("dir") or str(LAB_DIR_DEFAULT)},
            {"kind": "select", "id": "distro", "label": "System in the VMs:", "value": cur.get("distro", "ubuntu"),
             "options": [(v[0], k) for k, v in LAB_IMAGES.items()]},
            {"kind": "select", "id": "ram", "label": "Memory per VM:", "value": str(cur.get("ram", 2048)),
             "options": [("1 GB (tight; no Docker exercise)", "1024"), ("2 GB", "2048"), ("4 GB", "4096")]},
            {"kind": "select", "id": "data", "label": "Size of each blank disk:", "value": str(cur.get("data", 5)),
             "options": [("2 GB", "2"), ("5 GB", "5"), ("10 GB", "10")]},
            {"kind": "checkbox", "id": "copy", "value": True, "label": "Copy this backupmanager into lab-main"},
        ]
        store_opts, store_fields = vm_store_fields(cur.get("store_kind", ""), cur.get("store", ""), "bmlab")
        if cur.get("store"):
            fields.append({"kind": "note", "value": f"[dim]Last time: {cur['store']} "
                                                    f"({ {'zvol': 'ZFS zvols', 'btrfs': 'Btrfs'}.get(cur.get('store_kind'), 'a folder')})"
                                                    "[/dim]"})
        fields += store_fields + [
            {"kind": "checkbox", "id": "desktop", "value": bool(cur.get("desktop")),
             "label": "Also a desktop client VM (lab-desktop: Xfce, its screen opens in its exercise — 3 GB more "
                      "memory, ~1 GB download inside it)"},
        ]

        def validate(v: dict) -> str | None:
            d = os.path.expanduser(v["dir"].strip())
            if not d.startswith("/"):
                return "Use a full path."
            if os.path.isdir(d) and os.listdir(d) and not os.path.exists(os.path.join(d, "lab-up.sh")):
                return "That folder has other things in it — pick an empty or new folder."
            if not str(v.get("store", "")).strip():
                return "Choose where the VMs' disks go: a ZFS pool, a Btrfs file system or a folder."
            sk, sw, free = vm_store_choice(store_opts, v)
            if not sw:
                return "Type the folder for the VMs' disks."
            if free is not None and free < 15 * 1024 ** 3:
                return f"Only {human_size(free)} free there — the lab wants at least 15 GB (its disks grow as used)."
            return vm_store_problem(sk, sw)

        def go(v: dict | None, moved_ok: bool = False) -> None:
            if not v:
                return
            d = Path(os.path.expanduser(v["dir"].strip()))
            sk, sw, _free = vm_store_choice(store_opts, v)
            if not moved_ok and cur.get("store") and (sk, sw) != (cur.get("store_kind"), cur.get("store")) and \
                    _run_quiet(lab_cmd(["virsh", "-c", "qemu:///system", "dominfo", "lab-main"]), timeout=20)[0] == 0:
                self._confirm("🧪 Your lab already exists somewhere else",
                              f"The lab you built has its VMs' disks in [bold]{cur['store']}[/bold]. The new scripts "
                              f"would use [bold]{sw}[/bold] — and then ./lab-down.sh no longer finds the old disks.\n\n"
                              "Best: 🧹 Remove the Lab first, then create it again in the new place. Or carry on — the "
                              f"old VMs stay until you remove them by hand (virsh undefine lab-… and the disks in "
                              f"{cur['store']}).", "Write the new scripts anyway", lambda: go(v, True), "warning")
                return
            files = lab_files(v["distro"], int(v["ram"]), 20, int(v["data"]),
                              str(running_script_path()) if v["copy"] else "", bool(v.get("desktop")), sk, sw)
            try:
                d.mkdir(parents=True, exist_ok=True)
                for name, text in files.items():
                    (d / name).write_text(text)
                    (d / name).chmod(0o755 if name.endswith(".sh") else 0o644)
            except OSError as e:
                self._result("🧪 Practice lab", False, f"Couldn't write {d}: {e.strerror or e}")
                return
            self.state["lab"] = {"dir": str(d), "distro": v["distro"], "ram": int(v["ram"]), "data": int(v["data"]),
                                 "desktop": bool(v.get("desktop")), "store_kind": sk, "store": sw}
            save_state(self.state)
            log_activity("Lab", f"Practice lab folder written: {d}")
            self._lab_show()
            if build_after:
                self._lab_build_now()
                return
            self._menu_fns(f"🧪 The lab's scripts are in {d}", [
                ("▶ Build the lab now (runs ./lab-up.sh here — asks for sudo)", self._lab_build_now),
                ("📖 Read the guide first", lambda: self._show_text("🧪 Practice lab", (d / "README-LAB.md").read_text())),
                ("Later — I'll run ./lab-up.sh myself", lambda: None)])
        self.push_screen(FormModal("🏗 Create the practice lab", fields, "Write the scripts", "success", validate), go)

    def _lab_preflight(self, then) -> None:
        """Before building: tools installed (offers to install them), libvirt running, you allowed to use it, KVM."""
        deps = ["libvirt", "virtinst", "qemu-img", "curl", "ssh"] + \
            (["virt-viewer"] if (self.state.get("lab") or {}).get("desktop") and graphical_session() else [])
        if not self.require_dep_ids(deps, "Building the practice lab"):
            return
        self._lab_preflight_check(then)

    @work(thread=True, exclusive=True, group="lab")
    def _lab_preflight_check(self, then) -> None:
        rc, out = _run_quiet(lab_cmd(["virsh", "-c", "qemu:///system", "list", "--all"]), timeout=30)
        kvm = os.path.exists("/dev/kvm")
        if rc == 0:
            if not kvm:
                self.call_from_thread(self._confirm, "🐢 No hardware virtualization",
                                      "/dev/kvm doesn't exist: virtualization is off in the BIOS/UEFI (Intel VT-x / "
                                      "AMD-V), or this is itself a VM without nested virtualization. The lab still "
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
            why.append(f"• add you ({user}) to the 'libvirt' group, so the lab runs without root — this applies "
                       "to new logins; this time the lab is started with it already (sg libvirt)")
        if not steps:
            self.call_from_thread(self._result, "🧪 Practice lab", False,
                                  f"libvirt is installed but doesn't answer:\n{out.strip()[-600:]}\n\nTry: "
                                  f"sudo systemctl restart {svc} — then build again.")
            return

        def go() -> None:
            self._run_terminal_steps(steps, "🧪 Getting libvirt ready for the practice lab")
            self._lab_preflight_check(then)   # check again (and build) once it answers
        self.call_from_thread(
            self._confirm, "🧪 libvirt needs two settings", "To run the lab's VMs, these system settings change:\n"
            + "\n".join(why) + "\n\nCommands:\n" + "\n".join("  " + shlex.join(c) for c in steps) +
            "\n\nUndo later: sudo gpasswd -d " + user + " libvirt ; sudo systemctl disable --now " + svc,
            "Do it", go, "warning")

    def _lab_built(self) -> bool:
        return _run_quiet(lab_cmd(["virsh", "-c", "qemu:///system", "dominfo", "lab-main"]), timeout=20)[0] == 0

    def _lab_up(self) -> None:
        """▶ Build / Start It: a lab that exists is just started; a new one first asks how and where (every time)."""
        d = self._lab_dir()
        if (d / "lab-up.sh").exists() and self._lab_built():
            self._lab_preflight(lambda: self._lab_up_run(start_only=True))
            return
        self._lab_create(build_after=True)

    def _lab_build_now(self) -> None:
        self._lab_preflight(self._lab_up_run)

    def _lab_up_run(self, start_only: bool = False) -> None:
        d = self._lab_dir()
        intro = ("🧪 Starting the practice lab's VMs (they were switched off)." if start_only else
                 "🧪 Building the practice lab — the first time downloads a cloud image and installs packages in "
                 "the VMs (5–15 minutes).")
        ok = self._run_terminal_steps([lab_cmd(["bash", str(d / "lab-up.sh")])], intro)
        self._lab_show()
        if not ok:
            self._result("🧪 Practice lab", False, "lab-up.sh stopped with an error — its output is in the terminal "
                         "above it. Fix that and press ▶ Build / Start It again: it carries on where it stopped.")
            return
        self._menu_fns("🧪 The lab is " + ("running" if start_only else "built and running"), [
            ("🖥 Open lab-main and the exercises", self._lab_open),
            ("Not now — 🖥 Open lab-main when you're ready", lambda: None)])

    def _lab_guide_start(self) -> tuple[Path, list | None]:
        """Open the instructions window (lab-guide.py) in a new terminal, unless it's open already.
        Returns the script's path and the window command (None = no graphical terminal here)."""
        d = self._lab_dir()
        guide = d / "lab-guide.py"
        if not guide.exists():   # labs made before the guide window existed
            guide.write_text(lab_guide_py())
            guide.chmod(0o755)
        win = term_cmd("🧪 Lab instructions", lab_cmd([sys.executable, str(guide)]))
        if win and not (getattr(self, "_lab_guide_proc", None) and self._lab_guide_proc.poll() is None):
            try:
                self._lab_guide_proc = subprocess.Popen(win, start_new_session=True, stdout=subprocess.DEVNULL,
                                                        stderr=subprocess.DEVNULL, cwd=str(d))
            except OSError:
                win = None
        return guide, win

    def _lab_guide_window(self) -> None:
        """🪟 Re-open the Instructions Window — for when it was closed (or never showed up)."""
        if not (self._lab_dir() / "id_lab").exists():
            self._result("🪟 Instructions window", False, "The lab hasn't been built yet — ▶ Build / Start It first.")
            return
        running = getattr(self, "_lab_guide_proc", None) and self._lab_guide_proc.poll() is None
        guide, win = self._lab_guide_start()
        if win:
            self._result("🪟 Instructions window", True,
                         ("It's already open — look for the window called '🧪 Lab instructions' (it may be behind "
                          "this one)." if running else "Opened the instructions window in a new terminal.") +
                         f"\n\nYou can also start it yourself in any terminal on this computer:\n\n"
                         f"    python3 {guide}")
        else:
            self._show_text("🪟 Instructions window", "No graphical terminal was found here, so open one yourself "
                            f"(a second terminal, tab or tmux pane) on this computer and run:\n\n    python3 {guide}"
                            "\n\nIt follows the step you're on in backupmanager-lab and shows the whole text.")

    def _lab_open(self) -> None:
        """Log in to lab-main and start backupmanager there (copying this version over first)."""
        d = self._lab_dir()
        if not (d / "id_lab").exists():
            self._result("🖥 Open lab-main", False, "The lab hasn't been built yet — ▶ Build / Start It first.")
            return
        ip = f"{LAB_NET}.{LAB_VMS[0][1]}"
        ssh = ["-i", str(d / "id_lab"), "-o", f"UserKnownHostsFile={d / 'known_hosts'}",
               "-o", "StrictHostKeyChecking=accept-new", "-o", "ConnectTimeout=8"]
        rc, _o = _run_quiet(["ssh", *ssh, "-o", "BatchMode=yes", f"lab@{ip}", "true"], timeout=30)
        if rc != 0:
            self._confirm("🖥 lab-main isn't answering", "It's probably switched off (after a reboot of this "
                          "computer, the lab VMs stay off). Start the lab now? (▶ Build / Start It — the VMs "
                          "that exist are just started.)", "▶ Start the lab", self._lab_up, "primary")
            return
        guide, win = self._lab_guide_start()
        steps = []
        me = running_script_path()
        if me.exists():
            steps.append(["scp", "-q", *ssh, str(me), f"lab@{ip}:backupmanager.py"])
            mod, _bad = module_file("vmlab")       # backupmanager-lab needs this module too (the exercises)
            if mod:
                steps.append(["ssh", *ssh, "-o", "BatchMode=yes", f"lab@{ip}", "mkdir -p ~/modules"])
                steps.append(["scp", "-q", *ssh, str(mod), f"lab@{ip}:modules/vmlab.py"])
        with self.suspend():
            if not win:
                print(f"\n📋 For the instructions window, open another terminal and run:\n     python3 {guide}\n",
                      flush=True)
            print(f"\n🧪 Connecting to lab-main ({ip}) and starting backupmanager-lab (the guided version) there.\n"
                  "   Quit it (q) or log out to come back here. The first start sets up its Python packages.\n",
                  flush=True)
            for c in steps:
                subprocess.run(c)
            pw = ""
            try:
                pw = (d / "lab-password").read_text().strip()
            except OSError:
                pass
            prep = ((f"[ -f {LAB_PW_FILE} ] || echo {shlex.quote(pw)} | sudo tee {LAB_PW_FILE} >/dev/null; "
                     if pw else "") + f"chmod +x ~/backupmanager.py; [ -f {LAB_MARKER} ] || echo lab-main | sudo tee {LAB_MARKER} "
                    ">/dev/null; [ -x /usr/local/bin/backupmanager-lab ] || printf '#!/bin/sh\\nexec \"$HOME/"
                    "backupmanager.py\" --lab \"$@\"\\n' | sudo tee /usr/local/bin/backupmanager-lab >/dev/null; "
                    "sudo chmod 755 /usr/local/bin/backupmanager-lab; backupmanager-lab; exec bash -l")
            subprocess.run(["ssh", "-t", *ssh, f"lab@{ip}", prep])
        self.refresh()

    def _lab_down(self) -> None:
        d = self._lab_dir()
        if not (d / "lab-down.sh").exists():
            self._result("🧪 Practice lab", False, "There's no lab folder to remove.")
            return
        self._confirm("🧹 Remove the practice lab?",
                      "Deletes the VMs lab-main, lab-nas and lab-cloud, their disks and snapshots, and the bmlab "
                      f"network. Only the lab — nothing else on this computer. The scripts in {d} stay.",
                      "🧹 Remove it", lambda: (self._run_terminal_steps([lab_cmd(["bash", str(d / "lab-down.sh")])]),
                                               self._lab_show()), variant="error")

    def _lab_info(self) -> None:
        d = self._lab_dir()
        pw = ""
        try:
            pw = (d / "lab-password").read_text().strip()
        except OSError:
            pass
        vms = LAB_VMS + ([LAB_DESKTOP] if (self.state.get("lab") or {}).get("desktop") else [])
        rows = "\n".join(f"  lab-{n:8} {LAB_NET}.{ip:<4}  ssh: {d}/lab-ssh.sh {n}" for n, ip, _x in vms)
        self._show_text("🔑 Lab connection details", f"{rows}\n\nUser: lab    Password: {pw or '(made by lab-up.sh)'}\n"
                        f"SSH key: {d}/id_lab\n\nPretend cloud (MinIO, S3):\n  endpoint  http://{LAB_NET}.12:9000\n"
                        f"  access key labadmin   secret: the password above\n  buckets   backups, locked "
                        f"(Object Lock — nothing can be deleted for 1 day)\n  console   http://{LAB_NET}.12:9001\n\n"
                        "These are lab-only throw-away credentials.")

    def _lab_row_menu(self) -> list:
        e = self._table_row("lab-table", LAB_EXERCISES)
        if not e:
            return []
        i = LAB_EXERCISES.index(e)
        done = set(self.state.get("lab_done") or [])

        def toggle() -> None:
            s = set(self.state.get("lab_done") or [])
            s ^= {e["id"]}
            self.state["lab_done"] = sorted(s)
            save_state(self.state)
            self._lab_show()
        return [("📖 Show the steps", lambda: self._show_text(f"🧪 {i + 1}. {e['title']}",
                                                             f"Where: {e['where']}\n\n{menu_paths_in(e['steps'])}")),
                (("⬜ Mark as not done" if e["id"] in done else "✅ Mark as done"), toggle)]

    # ----- 🧪 lab guide panel (backupmanager-lab only) -----
    def _tutor_break(self) -> None:
        def pick(a: str, title: str, desc: str) -> None:
            def run() -> None:
                def w() -> None:
                    ok, out = lab_fault_run(a)
                    log_activity("Lab", f"Simulated failure: {title}", out)
                    self.call_from_thread(self._result, f"💥 {title}", ok, out + (
                        "" if a == "heal" or not ok else "\n\n💥 › 🩹 Undo every simulated failure puts it right."))
                self.run_worker(w, thread=True, group="lab-fault")
            self._confirm(title, desc + "\n\nOnly lab-main's lab disks and its connections to the other lab VMs are "
                          "touched.", "Do it" if a != "heal" else "Undo them", run, "warning")
        self._menu_fns("💥 Simulate a failure on lab-main", [
            (f"{t}", (lambda a=a, t=t, d=d: pick(a, t, d))) for a, t, d in LAB_FAULTS] +
            [("📋 What's broken right now?", lambda: self.run_worker(
                lambda: self.call_from_thread(self._result, "💥 Simulated failures", True,
                                              lab_fault_run("status")[1] or "Nothing is broken."),
                thread=True, group="lab-fault"))])

    def action_toggle_tutor(self) -> None:
        if LAB_MODE:
            self._tutor_button("hide")

    def _tutor_pos(self) -> int:
        return max(0, min(int(self.state.get("lab_pos") or 0), len(LAB_EXERCISES) - 1))

    def _tutor_done(self, ex: dict, i: int) -> bool:
        cid = ex["tasks"][i][2]
        key = f"{ex['id']}:{i}"
        return key in (self.state.get("lab_ticks") or []) or (bool(cid) and key in getattr(self, "_tutor_auto", set()))

    def _tutor_current(self) -> tuple[dict, int | None]:
        ex = LAB_EXERCISES[self._tutor_pos()]
        return ex, next((i for i in range(len(ex["tasks"])) if not self._tutor_done(ex, i)), None)

    def _tutor_render(self) -> None:
        if not LAB_MODE:
            return
        ex, cur = self._tutor_current()
        pos = self._tutor_pos()
        lines = [f"[bold]🧪 Lab {pos + 1}/{len(LAB_EXERCISES)}: {ex['title']}[/bold]", f"[dim]{ex['where']}[/dim]", ""]
        if ex.get("intro"):
            lines += [f"[italic]{ex['intro']}[/italic]", ""]
        for i, (text, _v, cid) in enumerate(ex["tasks"]):
            text = lab_text(text)
            mark = "✅" if self._tutor_done(ex, i) else ("👉" if i == cur else "⬜")
            body = text if i == cur else (text[:70] + ("…" if len(text) > 70 else ""))
            lines.append(f"{mark} {body}" + ("" if cid or i != cur else "  [dim](tick ✔ when done)[/dim]"))
            lines.append("")
        no_desk = ex["id"] == "desktop" and not lab_has_desktop()
        if no_desk:
            lines.insert(2, "[yellow]This lab has no desktop VM (tick 'desktop client' when creating the lab). "
                            "▶▶ skips it.[/yellow]")
        if cur is None:
            lines.append("[green]All done here — ▶▶ for the next exercise.[/green]")
        win = {} if no_desk else LAB_PHASE_WINDOWS.get(ex["id"], {})
        prog = {"pos": pos, "total": len(LAB_EXERCISES), "title": ex["title"], "where": ex["where"],
                "intro": ex.get("intro", ""),
                "finished": cur is None, "terminals": [list(t) for t in win.get("terminals", [])],
                "gui": bool(win.get("gui")), "updated": time.time(),
                "steps": [{"text": lab_text(t), "done": self._tutor_done(ex, i), "current": i == cur}
                          for i, (t, _v, _c) in enumerate(ex["tasks"])]}
        try:
            LAB_PROGRESS.parent.mkdir(parents=True, exist_ok=True)
            tmp = LAB_PROGRESS.with_suffix(".tmp")
            tmp.write_text(json.dumps(prog))
            tmp.replace(LAB_PROGRESS)
        except OSError:
            pass
        self._tutor_popup(ex, cur)
        done = sum(e["id"] in (self.state.get("lab_done") or []) for e in LAB_EXERCISES)
        lines.append(f"[dim]{done} of {len(LAB_EXERCISES)} exercises finished · checks refresh by themselves[/dim]")
        try:
            self.query_one("#lab-tutor-text", Static).update("\n".join(lines))
        except Exception:
            pass

    @work(thread=True, exclusive=True, group="lab-tutor")
    def _tutor_check(self) -> None:
        ex = LAB_EXERCISES[self._tutor_pos()]
        if any("@@STID@@" in t[0] for t in ex["tasks"]) and not _LAB_STID["id"] and shutil.which("syncthing"):
            _LAB_STID["id"] = syncthing_status().get("id", "")
        auto = set(getattr(self, "_tutor_auto", set()))
        for i, (_t, _v, cid) in enumerate(ex["tasks"]):
            if cid and f"{ex['id']}:{i}" not in auto and lab_check(cid, self.state):
                auto.add(f"{ex['id']}:{i}")
        self._tutor_auto = auto

        def after() -> None:
            if all(self._tutor_done(ex, i) for i in range(len(ex["tasks"]))) and \
                    ex["id"] not in (self.state.get("lab_done") or []):
                self.state["lab_done"] = sorted(set(self.state.get("lab_done") or []) | {ex["id"]})
                save_state(self.state)
                self.notify(f"🧪 Exercise finished: {ex['title']}", timeout=8)
            self._tutor_render()      # (also shows a waiting step pop-up, once no dialog is open)
        self.call_from_thread(after)

    def _tutor_popup(self, ex: dict, cur: int | None) -> None:
        """A new step: show it in the middle of the screen (once), with a button to the right page."""
        key = (ex["id"], cur)
        if key == getattr(self, "_tutor_shown", None) or "PYTEST_CURRENT_TEST" in os.environ and \
                not getattr(self, "_tutor_popups_in_tests", False):
            return
        if len(self.screen_stack) > 1:      # a dialog is open: show it when that's closed
            return
        self._tutor_shown = key
        pos = LAB_EXERCISES.index(ex)
        if cur is None:
            body = f"✅ Exercise {pos + 1} — {ex['title']} — is finished.\n\n▶▶ in the guide panel for the next one."
            self.push_screen(FormModal("🧪 Well done", [{"kind": "note", "value": body}], "▶▶ Next exercise",
                                       "success"), lambda v: v is not None and self._tutor_button("next"))
            return
        text, view, cid = ex["tasks"][cur]
        text = lab_text(text)
        first = cur == 0
        body = ((f"[bold]Exercise {pos + 1}: {ex['title']}[/bold]\n[dim]{ex['where']}[/dim]\n\n"
                 + (f"{ex['intro']}\n\n" if ex.get("intro") else "") if first else "") +
                f"[bold]Step {cur + 1} of {len(ex['tasks'])}[/bold]\n\n{text}\n\n" +
                ("[dim]This step ticks itself once it's done.[/dim]" if cid else
                 "[dim]Tick ✔ in the guide panel when it's done.[/dim]"))
        self.push_screen(FormModal("🧪 Your next step", [{"kind": "note", "value": body}], "▶ Take me there",
                                   "primary"), lambda v: v is not None and self._switch_to_view(view))

    def _tutor_button(self, act: str) -> None:
        ex, cur = self._tutor_current()
        if act in ("prev", "next"):
            self.state["lab_pos"] = max(0, min(self._tutor_pos() + (1 if act == "next" else -1), len(LAB_EXERCISES) - 1))
            save_state(self.state)
            self._tutor_render()
            self._tutor_check()
        elif act == "go":
            if cur is None:
                self.set_status("This exercise is finished — ▶▶ for the next one.")
            else:
                self._switch_to_view(ex["tasks"][cur][1])
        elif act == "tick":
            if cur is None:
                return
            if ex["tasks"][cur][2]:
                self.set_status("Checking… (this step ticks itself when it's really done)")
                self._tutor_check()
                return
            ticks = set(self.state.get("lab_ticks") or [])
            ticks.add(f"{ex['id']}:{cur}")
            self.state["lab_ticks"] = sorted(ticks)
            save_state(self.state)
            self._tutor_check()
        elif act == "break":
            self._tutor_break()
        elif act == "hide":
            try:
                p = self.query_one("#lab-tutor")
                p.display = not p.display
            except Exception:
                pass
        elif act == "wider":     # 50 → 75 → 100 columns → back to 50
            try:
                p = self.query_one("#lab-tutor")
                if p.has_class("wider"):
                    p.remove_class("wider")
                elif p.has_class("wide"):
                    p.remove_class("wide")
                    p.add_class("wider")
                else:
                    p.add_class("wide")
            except Exception:
                pass
        elif act == "full":
            self._tutor_full()

    def _tutor_full(self) -> None:
        """📖 Read in full: the whole exercise in a big window, and how to get the instructions window back."""
        ex, cur = self._tutor_current()
        pos = self._tutor_pos()
        parts = [f"Lab {pos + 1}/{len(LAB_EXERCISES)}: {ex['title']}   ({ex['where']})", ""]
        if ex.get("intro"):
            parts += [ex["intro"], ""]
        for i, (text, _v, _c) in enumerate(ex["tasks"]):
            mark = "✅" if self._tutor_done(ex, i) else ("👉" if i == cur else "⬜")
            parts += [f"{mark} Step {i + 1} of {len(ex['tasks'])}", lab_text(text), ""]
        parts += ["─" * 40,
                  "Lost the instructions window on your own computer? On your computer: Practice Lab › 🪟 Re-open "
                  "the Instructions Window — or, in any terminal there, run:  python3 lab-guide.py  in the lab's "
                  "folder. (F2 hides / shows this panel; ⇔ Wider makes it wider.)"]
        self._show_text(f"🧪 Lab {pos + 1}: {ex['title']}", "\n".join(parts))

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
            items = dr_plan_items(entries, src["paths"], skip, threshold,
                                  {os.path.dirname(dr_unmap(st["file"], maps)) for st in plan["stacks"]})
            for it in items:
                it.update(src=si, target=dr_target(it["path"], maps), overlay=True)
                if plan["mode"] == "full" and it["action"] == "share":
                    it["action"] = "restore"
                if plan["mode"] == "scratch" and kind in ("restic", "backrest") and it["action"] == "restore":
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
        for hs in dr_host_stacks():
            if hs["file"] in have_files:
                continue
            try:
                text = Path(hs["file"]).read_text(errors="replace")
            except OSError:
                continue
            files = [hs["file"]] + ([hs["dir"] + "/.env"] if os.path.exists(hs["dir"] + "/.env") else [])
            st = dr_stack(hs["file"], text, Path(files[1]).read_text(errors="replace") if len(files) > 1 else "", [])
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
                                       plan["sources"][it["src"]]["kind"] in ("restic", "backrest") else []) +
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
            py = str(VENV_PYTHON) if VENV_PYTHON.exists() else (shutil.which("python3") or sys.executable)
            try:
                d.mkdir(parents=True, exist_ok=True)
                os.chmod(d, 0o700)
                for name, text in dr_files(plan, py, str(running_script_path())).items():
                    (d / name).write_text(text)
                    (d / name).chmod(0o755 if name.endswith((".sh", ".py")) else 0o600)
            except OSError as e:
                self._result("🚑 Recovery rehearsal", False, f"Couldn't write {d}: {e.strerror or e}")
                return
            rs = [x for x in self.state.get("rehearsals") or [] if x.get("dir") != str(d)]
            rec = {"name": plan["name"], "dir": str(d), "from": [s["label"] for s in plan["sources"]],
                   "created": time.time()}
            rs.append(rec)
            self.state["rehearsals"] = rs
            save_state(self.state)
            log_activity("Rehearsal", f"Recovery rehearsal planned: {plan['name']} ({d})")
            self._dr_show()
            self._menu_fns(f"🚑 {plan['name']} is planned — its scripts are in {d}", [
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
                              "it.", "Run it anyway", lambda: self._lab_preflight(lambda: go()), variant="error",
                              footer="Make room or re-plan with fewer folders copied instead.")
            else:
                self._lab_preflight(lambda: go())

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
        self._confirm(f"🧹 End the rehearsal '{r['name']}'?",
                      "Removes the rehearsal VM and its disk, closes the read-only views of your backups and deletes the "
                      "restored copies on this computer (they hold copies of your passwords). Your backups, your real "
                      "folders and the plan stay — run it again any time.", "🧹 End it",
                      lambda: (self._run_terminal_steps([lab_cmd(["bash", str(Path(r["dir"]) / "rehearse.sh"), "down"])]),
                               self._dr_show()), variant="warning")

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

        def remove() -> None:
            self._run_terminal_steps([lab_cmd(["bash", str(Path(r["dir"]) / "rehearse.sh"), "down"])])
            install_dr_timer(r, False)
            shutil.rmtree(r["dir"], ignore_errors=True)
            self.state["rehearsals"] = [x for x in self.state.get("rehearsals") or [] if x is not r]
            save_state(self.state)
            self._dr_show()
        return [("▶ Run it now", lambda: self._dr_run(r)), ("📄 The last recovery report", lambda: self._dr_report(r)),
                ("🖥 Log in to the VM", lambda: self._dr_ssh(r)),
                ("🧹 End it (remove the VM and the restored files)", lambda: self._dr_down(r)),
                (("🗓 Stop the monthly rehearsal" if r.get("monthly") else "🗓 Rehearse every month…"), monthly),
                ("📖 What it does / its scripts", lambda: self._show_text("🚑 " + r["name"], (
                    Path(r["dir"]) / "README.md").read_text() if (Path(r["dir"]) / "README.md").exists() else "—")),
                ("🗑 Remove this rehearsal (VM, restored files and its folder)", lambda: self._confirm(
                    f"🗑 Remove '{r['name']}'?", f"Ends it if it's running and deletes {r['dir']}. Your backups aren't "
                    "touched.", "Remove", remove, variant="warning"))]


_attach_app_methods(_ModuleAppMethods)
