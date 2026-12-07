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


