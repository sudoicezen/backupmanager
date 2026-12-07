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


