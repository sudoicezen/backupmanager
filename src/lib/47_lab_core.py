# --- 🧪 PRACTICE LAB (core part): lab mode, the lab password, and the check that this is a lab VM ---
LAB_MARKER = Path("/etc/backupmanager-lab")
LAB_MODE = False          # set by --lab (backupmanager-lab) after lab_env_ok() passed
LAB_VIEWS = {"view-home", "view-ssh", "view-remotes", "view-mounts", "view-syncs", "view-everywhere", "view-disks", "view-fstab",
             "view-zfs", "view-zfs-snap", "view-btrfs", "view-btrfs-snap", "view-restic", "view-borg",
             "view-docker", "view-modules", "view-recovery", "view-seccheck", "view-ransom", "view-cfgbak",
             "view-doctor", "view-notify", "view-logs", "view-activity", "view-findfile", "view-schedule",
             "view-osalerts", "view-diskhealth", "view-servers", "view-syncthing", "view-updates", "view-backups",
             "view-uptime", "view-debug"}

# Each task: (what to do, the page it's done on, an automatic check id — "" = you tick it yourself)

LAB_PW_FILE = Path("/etc/backupmanager-lab-password")   # lab VMs only: the throw-away lab password, for the steps


def lab_password() -> str:
    try:
        return LAB_PW_FILE.read_text().strip() if LAB_MARKER.exists() else ""
    except OSError:
        return ""


def lab_or_random(n: int = 24) -> str:
    """A new password: inside the practice lab, simply the lab password (easy to type, nothing real to protect);
    everywhere else a strong random one."""
    return (lab_password() if LAB_MODE else "") or secrets.token_urlsafe(n)



def lab_env_ok() -> tuple[bool, str]:
    """backupmanager-lab only runs inside a practice-lab VM: a virtual machine (not a container, not real
    hardware) that carries the lab marker. Both must be true; there's no override."""
    virt = ""
    if shutil.which("systemd-detect-virt"):
        try:
            r = subprocess.run(["systemd-detect-virt", "--vm"], capture_output=True, text=True, timeout=10)
            virt = r.stdout.strip() if r.returncode == 0 else ""
        except (OSError, subprocess.TimeoutExpired):
            virt = ""
    if not virt:
        try:
            flags = "hypervisor" in Path("/proc/cpuinfo").read_text()
        except OSError:
            flags = False
        try:
            vendor = (Path("/sys/class/dmi/id/sys_vendor").read_text() + " " +
                      Path("/sys/class/dmi/id/product_name").read_text()).lower()
        except OSError:
            vendor = ""
        if flags and any(v in vendor for v in ("qemu", "kvm", "innotek", "virtualbox", "vmware", "microsoft",
                                                "xen", "parallels", "bochs", "red hat", "proxmox")):
            virt = vendor.split()[0]
    if not virt or virt == "none":
        return False, "this isn't a virtual machine (real hardware, or a container)"
    if not LAB_MARKER.exists():
        return False, (f"this virtual machine isn't a practice-lab VM ({LAB_MARKER} is missing — the lab's own "
                       "VMs have it; for a VM you made by hand see README-LAB.md)")
    return True, f"practice-lab VM ({virt}, {(LAB_MARKER.read_text().split() or ['lab'])[0]})"


def menu_path(view_id: str) -> str:
    """Where a page is in the menu right now, e.g. '🧰 Backup Tools › Restic' — so texts that point at a page
    (the lab's steps) follow the menu whenever it changes."""
    cats = dict((c, l) for l, c in MENU_CATEGORIES)
    for cat, items in CATEGORY_UTILITIES.items():
        for label, v in items:
            if v == view_id:
                return f"{cats.get(cat, cat)} › {label.split(':')[0].split(' (')[0]}"
    return SUB_VIEW_LABELS.get(view_id, view_id)


def menu_paths_in(text: str) -> str:
    return re.sub(r"@@MENU:(view-[a-z0-9-]+)@@", lambda m: menu_path(m.group(1)), text)


