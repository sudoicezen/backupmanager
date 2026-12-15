#!/usr/bin/env bash
# backupmanager: check the app on the supported distros, each in a throw-away VM (libvirt, your own session:
# qemu:///session — no sudo, no SSH). Each VM gets the app and a check script through cloud-init, runs them, writes
# BMCHK lines to its serial log and switches itself off; the results are collected here.
#
#   bash tools/distro-checks.sh                 all of them, one VM at a time
#   bash tools/distro-checks.sh rocky9 fedora   just these
#
# What it checks in each: the app starts and its self-test opens every page (with the distro's own Python); the
# platform check; the install plan for restic / rclone / borg — and actually runs it (EPEL + CRB on Rocky, a full
# update on Arch); a real restic backup + restore; the restore kit's syntax; and (where SELinux is on) whether a root
# unit starts a script in /usr/local/lib directly (the old way) and through /bin/bash (the new way).
# Needs: virt-install, qemu-img, genisoimage or xorriso, gzip, base64, curl, KVM. Downloads ~3 GB of cloud images once
# (kept in ~/.cache/backupmanager-distro-checks/images); each VM's disk is thrown away afterwards.
set -uo pipefail
HERE=$(cd "$(dirname "$0")/.." && pwd)
APP="$HERE/backupmanager.py"
WORK="${BM_DISTRO_WORK:-$HOME/.cache/backupmanager-distro-checks}"
IMG="$WORK/images"
mkdir -p "$IMG" "$WORK/run"
URI=qemu:///session
TIMEOUT_MIN=${BM_DISTRO_TIMEOUT:-35}

declare -A URL OSV
URL[ubuntu2204]=https://cloud-images.ubuntu.com/jammy/current/jammy-server-cloudimg-amd64.img; OSV[ubuntu2204]=ubuntu22.04
URL[ubuntu2404]=https://cloud-images.ubuntu.com/noble/current/noble-server-cloudimg-amd64.img; OSV[ubuntu2404]=ubuntu24.04
URL[debian12]=https://cloud.debian.org/images/cloud/bookworm/latest/debian-12-genericcloud-amd64.qcow2; OSV[debian12]=debian12
URL[rocky9]=https://dl.rockylinux.org/pub/rocky/9/images/x86_64/Rocky-9-GenericCloud-Base.latest.x86_64.qcow2; OSV[rocky9]=rocky9
URL[arch]=https://geo.mirror.pkgbuild.com/images/latest/Arch-Linux-x86_64-cloudimg.qcow2; OSV[arch]=archlinux
URL[tumbleweed]=https://download.opensuse.org/tumbleweed/appliances/openSUSE-Tumbleweed-Minimal-VM.x86_64-Cloud.qcow2; OSV[tumbleweed]=opensusetumbleweed
URL[fedora]=""   # (found at run time: the newest release's Cloud Base image)
OSV[fedora]=fedora-unknown
# (these images start only with UEFI: with the default BIOS they sit in the boot loader, printing nothing)
declare -A BOOT=([rocky9]=uefi [tumbleweed]=uefi)
ALL=(ubuntu2404 ubuntu2204 debian12 fedora rocky9 arch tumbleweed)

fedora_url() {   # the newest Fedora release's Generic Cloud image
    local base=https://download.fedoraproject.org/pub/fedora/linux/releases r f
    for r in $(curl -fsSL "$base/" 2>/dev/null | grep -oE 'href="[0-9]+/"' | grep -oE '[0-9]+' | sort -rn | head -n 3); do
        f=$(curl -fsSL "$base/$r/Cloud/x86_64/images/" 2>/dev/null | grep -oE 'Fedora-Cloud-Base-Generic[^"]*x86_64\.qcow2' | head -n 1)
        [[ -n "$f" ]] && { echo "$base/$r/Cloud/x86_64/images/$f"; return 0; }
    done
    return 1
}

# the check script that runs inside each VM (as root, by cloud-init); it prints BMCHK lines to the serial console
read -r -d '' CHECK <<'CHK'
#!/bin/bash
D="$1"; U=bmtest; H=/home/$U
out() { echo "BMCHK $D $*" | tee -a /root/bmchk.log > /dev/ttyS0; }
out "INFO $(. /etc/os-release; echo "$PRETTY_NAME") · kernel $(uname -r) · python3 $(python3 -V 2>&1 | cut -d' ' -f2)"
# 1. the Python bits the app's first start would otherwise ask to install (a non-interactive start can't answer)
case "$D" in
    ubuntu*|debian*) apt-get update -qq && DEBIAN_FRONTEND=noninteractive apt-get install -y -qq python3-venv >/dev/null ;;
    fedora) dnf -y -q install python3-pip >/dev/null ;;
    rocky9) dnf -y -q install python3.12 python3.12-pip >/dev/null ;;     # (system python3 is 3.9: the app should re-run with 3.12)
    arch) pacman -Sy --noconfirm --needed python >/dev/null ;;
    tumbleweed) zypper -n -q in python3 python3-pip >/dev/null ;;
esac
command -v getenforce >/dev/null && out "INFO SELinux: $(getenforce)"
id $U >/dev/null 2>&1 || useradd -m $U
echo "$U ALL=(ALL) NOPASSWD: ALL" > /etc/sudoers.d/90-bmtest; chmod 440 /etc/sudoers.d/90-bmtest
cp /root/backupmanager.py $H/ && chown $U: $H/backupmanager.py
loginctl enable-linger $U 2>/dev/null
# (where SELinux keeps cloud-init's su from starting the test user's shell (openSUSE) — a real user logs in through a
# normal session and never meets this — the user checks run with SELinux permissive; the root-unit checks below
# switch it back to enforcing, as SELinux matters there)
RELAXED=
if ! su - $U -c true >/dev/null 2>&1 && command -v setenforce >/dev/null; then
    setenforce 0 && RELAXED=1 && out "INFO su from cloud-init is refused here: user checks run with SELinux permissive"
fi
runas() { su - $U -c "$1"; }
asu() { runas "cd ~ && $*"; }
# 2. the app starts (the bootstrap builds its venv and installs Textual) and its self-test opens every page
asu "python3 backupmanager.py --version" >/dev/null 2>&1 && out "PASS --version" || out "FAIL --version"
R=$(asu "timeout 900 python3 backupmanager.py --self-test" 2>&1 | tail -n 4 | tr '\n' ' ')
case "$R" in *"No problems found"*) out "PASS self-test: $R" ;; *) out "FAIL self-test: $R" ;; esac
PY=$H/.config/backupmanager/venv/bin/python3
[ -x "$PY" ] || PY=python3
# (the app loaded as a module, in small helper files — no quoting through two shells)
cat > /tmp/bmload.py <<'PYX'
import importlib.util as u, sys, json, subprocess, os
sys.argv = ["x", "--bootstrapped"]
s = u.spec_from_file_location("bm", os.path.expanduser("~/backupmanager.py"))
m = u.module_from_spec(s); s.loader.exec_module(m)
what = os.environ.get("BMCHK_DO")
if what == "platform":
    print(m.platform_issue())
elif what == "plan":
    steps, notes = m.install_plan([{"id": "restic", "package": "restic"}, {"id": "rclone", "package": "rclone"}])
    print(json.dumps(steps)); print(json.dumps(notes))
    for c in steps:   # (run as the app would — through sudo; pacman can't be answered here: --noconfirm)
        if c[:2] == ["sudo", "pacman"] and "--noconfirm" not in c:
            c = c + ["--noconfirm"]
        r = subprocess.run(c, capture_output=True, text=True)
        print("RC", r.returncode, " ".join(c), (r.stderr or "")[-300:].replace("\n", " "))
elif what == "kit":
    open("/tmp/kit.sh", "w").write(m.RESTORE_KIT_SH)
PYX
chmod 644 /tmp/bmload.py
asu_py() { runas "BMCHK_DO=$1 $PY /tmp/bmload.py" 2>&1; }
# 3. platform check + the install plan for restic / rclone, then run it as the app would (sudo)
P=$(asu_py platform | tail -n 1)
[ "$P" = None ] && out "PASS platform check: supported" || out "FAIL platform check: $P"
asu_py plan > /root/plan.txt
out "INFO plan: $(head -n 2 /root/plan.txt | tr '\n' ' ' | cut -c1-500)"
grep '^RC [^0]' /root/plan.txt | while read -r l; do out "INFO plan step failed: $(echo "$l" | cut -c1-300)"; done
for t in restic rclone; do command -v $t >/dev/null && out "PASS installed by the plan: $t $($t version 2>/dev/null | head -n 1 | cut -c1-40)" || out "FAIL not installed by the plan: $t"; done
# 4. a real restic backup + restore
if command -v restic >/dev/null; then
    if RR=$(runas 'mkdir -p ~/src && head -c 200000 /dev/urandom > ~/src/a.bin && echo hi > ~/src/b.txt && export RESTIC_PASSWORD=pw && restic init -q -r ~/repo && restic -q -r ~/repo backup ~/src && restic -q -r ~/repo restore latest --target ~/out && [ "$(sha256sum < ~/src/a.bin)" = "$(sha256sum < ~/out$HOME/src/a.bin)" ]' 2>&1); then out "PASS restic backup + restore"
    else out "FAIL restic backup + restore: $(echo "$RR" | tail -n 3 | tr '\n' ' ' | cut -c1-300)"; fi
fi
# 5. the restore kit parses
asu_py kit >/dev/null && bash -n /tmp/kit.sh && out "PASS restore kit: bash -n" || out "FAIL restore kit"
[ -n "$RELAXED" ] && { setenforce 1; out "INFO SELinux: $(getenforce) for the root-unit checks"; }
# 6. SELinux: a root unit starting a script in /usr/local/lib — directly (the old units) and through /bin/bash (new)
mkdir -p /usr/local/lib/backupmanager
printf '#!/bin/bash\necho ran > /run/bmchk-$1\n' > /tmp/bmchk.sh
install -m 0700 /tmp/bmchk.sh /usr/local/lib/backupmanager/bmchk.sh
command -v restorecon >/dev/null && restorecon /usr/local/lib/backupmanager/bmchk.sh
out "INFO label: $(ls -Z /usr/local/lib/backupmanager/bmchk.sh 2>/dev/null | cut -d' ' -f1)"
printf '[Service]\nType=oneshot\nExecStart=/usr/local/lib/backupmanager/bmchk.sh direct\n' > /etc/systemd/system/bmchk-direct.service
printf '[Service]\nType=oneshot\nExecStart=/bin/bash /usr/local/lib/backupmanager/bmchk.sh bash\n' > /etc/systemd/system/bmchk-bash.service
systemctl daemon-reload
for v in direct bash; do
    systemctl start bmchk-$v.service >/dev/null 2>&1
    if [ -f /run/bmchk-$v ]; then out "$([ $v = bash ] && echo PASS || echo INFO) root unit, $v: ran"
    else out "$([ $v = bash ] && echo FAIL || echo INFO) root unit, $v: did NOT run ($(systemctl show -p Result --value bmchk-$v.service))"; fi
done
command -v ausearch >/dev/null && out "INFO SELinux denials: $(ausearch -m avc -ts recent 2>/dev/null | grep -c 'avc:  denied')"
out "DONE"
sync; sleep 2; poweroff
CHK

run_one() {
    local d="$1" url base disk seed log ud
    url="${URL[$d]}"
    if [[ "$d" == fedora ]]; then
        url=$(fedora_url) || { echo "BMCHK $d FAIL couldn't find the newest Fedora cloud image"; return; }
        OSV[fedora]="fedora$(echo "$url" | grep -oE 'releases/[0-9]+' | grep -oE '[0-9]+')"
    fi
    base="$IMG/$d.qcow2"
    if [[ ! -s "$base" ]]; then
        echo "== $d: downloading $(basename "$url")"
        # (download-ok: a developer's test image, booted only in a throw-away VM — never installed or run here)
        curl -fL --retry 3 -o "$base.part" "$url" && mv "$base.part" "$base" || { echo "BMCHK $d FAIL download"; rm -f "$base.part"; return; }
    fi
    disk="$WORK/run/$d.qcow2"; seed="$WORK/run/$d-seed.iso"; log="$WORK/run/$d-serial.log"
    rm -f "$disk" "$seed" "$log"
    qemu-img create -q -f qcow2 -F qcow2 -b "$base" "$disk" 20G
    mkdir -p "$WORK/run/$d-ci"
    ud="$WORK/run/$d-ci/user-data"
    {
        echo "#cloud-config"
        echo "write_files:"
        echo "  - path: /root/backupmanager.py"
        echo "    encoding: gz+b64"
        echo "    content: $(gzip -9c "$APP" | base64 -w0)"
        echo "  - path: /root/bmchk.sh"
        echo "    permissions: '0700'"
        echo "    encoding: b64"
        echo "    content: $(printf '%s\n' "$CHECK" | base64 -w0)"
        echo "runcmd:"
        echo "  - [ bash, /root/bmchk.sh, $d ]"
    } > "$ud"
    printf 'instance-id: bmchk-%s\nlocal-hostname: bmchk-%s\n' "$d" "$d" > "$WORK/run/$d-ci/meta-data"
    if command -v genisoimage >/dev/null; then
        genisoimage -quiet -output "$seed" -volid cidata -joliet -rock "$WORK/run/$d-ci/user-data" "$WORK/run/$d-ci/meta-data"
    else
        xorriso -as mkisofs -quiet -o "$seed" -V cidata -J -R "$WORK/run/$d-ci/user-data" "$WORK/run/$d-ci/meta-data"
    fi
    virsh -c "$URI" destroy "bmchk-$d" >/dev/null 2>&1; virsh -c "$URI" undefine "bmchk-$d" --nvram >/dev/null 2>&1
    echo "== $d: starting the VM (2 CPUs, 2 GB) — up to $TIMEOUT_MIN minutes"
    virt-install --connect "$URI" --name "bmchk-$d" --memory 2048 --vcpus 2 --import \
        --disk "path=$disk,format=qcow2" --disk "path=$seed,device=disk,bus=virtio" --cpu host-passthrough ${BOOT[$d]:+--boot "${BOOT[$d]}"} --os-variant "${OSV[$d]}" \
        --network user --graphics none --serial "file,path=$log" --noautoconsole >/dev/null 2>"$WORK/run/$d-install.err" \
      || virt-install --connect "$URI" --name "bmchk-$d" --memory 2048 --vcpus 2 --import \
        --disk "path=$disk,format=qcow2" --disk "path=$seed,device=disk,bus=virtio" --cpu host-passthrough ${BOOT[$d]:+--boot "${BOOT[$d]}"} --os-variant generic \
        --network user --graphics none --serial "file,path=$log" --noautoconsole >/dev/null 2>>"$WORK/run/$d-install.err" \
      || { echo "BMCHK $d FAIL couldn't start the VM: $(tail -n 2 "$WORK/run/$d-install.err" | tr '\n' ' ')"; return; }
    local end=$(( $(date +%s) + TIMEOUT_MIN * 60 ))
    while (( $(date +%s) < end )); do
        [[ "$(virsh -c "$URI" domstate "bmchk-$d" 2>/dev/null)" == "shut off" ]] && break
        grep -q "BMCHK $d DONE" "$log" 2>/dev/null && sleep 5 && break
        sleep 10
    done
    grep -a "BMCHK $d" "$log" 2>/dev/null | tr -d '\r' || true
    grep -aq "BMCHK $d DONE" "$log" 2>/dev/null || echo "BMCHK $d FAIL didn't finish within $TIMEOUT_MIN minutes (serial log: $log)"
    virsh -c "$URI" destroy "bmchk-$d" >/dev/null 2>&1; virsh -c "$URI" undefine "bmchk-$d" --nvram >/dev/null 2>&1
    rm -rf "$disk" "$seed" "$WORK/run/$d-ci"
}

[[ -r /dev/kvm && -w /dev/kvm ]] || { echo "No access to /dev/kvm: VMs would be far too slow."; exit 1; }
for t in virt-install qemu-img virsh curl gzip base64; do command -v $t >/dev/null || { echo "Missing: $t"; exit 1; }; done
TARGETS=("$@"); [[ ${#TARGETS[@]} -gt 0 ]] || TARGETS=("${ALL[@]}")
echo "=== backupmanager distro checks — $(date) · app $(grep -m1 '^APP_VERSION' "$APP" | cut -d'"' -f2)"
for d in "${TARGETS[@]}"; do
    [[ -n "${URL[$d]+x}" ]] || { echo "Unknown: $d (one of: ${ALL[*]})"; continue; }
    run_one "$d"
done
echo "=== done — cloud images kept in $IMG (delete it to free the space)"
