# --- 💽 Cloud images and libvirt access for the recovery rehearsal's throw-away VMs (the practice lab that also used
# them was retired in 2026.12.10.242) ---
LAB_IMAGES = {
    "ubuntu": ("Ubuntu 24.04 LTS (has ZFS and Btrfs)", "https://cloud-images.ubuntu.com/noble/current/"
               "noble-server-cloudimg-amd64.img", "ubuntu24.04"),
    "debian": ("Debian 12 (Btrfs; ZFS needs the contrib repository)", "https://cloud.debian.org/images/cloud/"
               "bookworm/latest/debian-12-generic-amd64.qcow2", "debian12"),
}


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
