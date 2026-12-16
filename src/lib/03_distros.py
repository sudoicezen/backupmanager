# --- LINUX DISTRIBUTIONS: Debian/Ubuntu, Fedora, RHEL/Rocky/Alma, Arch (+ openSUSE, Alpine) ---
_OS_RELEASE: dict = {}


def os_release() -> dict:
    """/etc/os-release as a dict — read once (it was read about 40 times on every page switch); a copy each time."""
    if not _OS_RELEASE:
        _OS_RELEASE["v"] = _read_os_release()
    return dict(_OS_RELEASE["v"])


def _read_os_release() -> dict:
    data: dict = {}
    for path in ("/etc/os-release", "/usr/lib/os-release"):
        try:
            for line in Path(path).read_text().splitlines():
                k, _, v = line.partition("=")
                if k.strip() and not k.startswith("#"):
                    data[k.strip()] = v.strip().strip('"').strip("'")
            break
        except OSError:
            continue
    return data


def distro_family(info: dict | None = None) -> str:
    """'debian', 'fedora', 'rhel', 'arch', 'suse', 'alpine' or 'other'."""
    info = os_release() if info is None else info
    ids = {info.get("ID", "").lower()} | set(info.get("ID_LIKE", "").lower().split())
    if ids & {"arch", "archlinux", "manjaro", "endeavouros", "garuda", "cachyos", "artix"}:
        return "arch"
    # (a Fedora relative may name rhel first — but its version is Fedora's, 20 and up; RHEL's relatives are at 7 to 10)
    if "fedora" in ids and info.get("VERSION_ID", "").split(".")[0].isdecimal() and \
            int(info["VERSION_ID"].split(".")[0]) >= 20:
        return "fedora"
    if ids & {"rhel", "centos", "rocky", "almalinux", "ol", "scientific", "eurolinux", "circle"}:
        return "rhel"
    if "fedora" in ids:
        return "fedora"
    if ids & {"debian", "ubuntu", "linuxmint", "pop", "raspbian", "kali", "elementary", "zorin"}:
        return "debian"
    if any(i.startswith(("suse", "opensuse", "sles")) for i in ids):
        return "suse"
    if "alpine" in ids:
        return "alpine"
    return "other"


DISTRO_FAMILY_LABELS = {
    "debian": "Debian / Ubuntu family", "fedora": "Fedora", "rhel": "Red Hat family (RHEL / Rocky / Alma)",
    "arch": "Arch family", "suse": "openSUSE / SLES", "alpine": "Alpine", "other": "unrecognised distro",
}


def distro_name() -> str:
    info = os_release()
    return info.get("PRETTY_NAME") or info.get("NAME") or os.uname().sysname


def aur_helper() -> str | None:
    for h in ("paru", "yay", "pikaur", "trizen"):
        if shutil.which(h):
            return h
    return None


def _epel_enabled() -> bool:
    try:
        if subprocess.run(["rpm", "-q", "epel-release"], capture_output=True).returncode == 0:
            return True
    except OSError:
        pass
    return any(Path("/etc/yum.repos.d").glob("epel*.repo"))


def install_plan(missing: list[dict], family: str | None = None) -> tuple[list[list[str]], list[str]]:
    """Commands to run in order to install `missing` on this distro, plus notes for anything that
    can't be installed automatically (AUR without a helper, third-party repos, live ISOs)."""
    family = family or distro_family()
    pm_name, prefix = detect_package_manager()
    if not pm_name:
        return [], ["No supported package manager found (apt, dnf, pacman, zypper, apk): install the "
                    "packages listed above by hand."]
    steps: list[list[str]] = []
    notes: list[str] = []
    repo_pkgs: list[str] = []
    aur_pkgs: list[str] = []
    need_epel = False
    info = os_release()
    os_id = info.get("ID", "").lower()
    plat = platform_issue()
    if plat and plat[0] in ("nosystemd", "immutable"):
        # (packages can't be installed from here the usual way — never offer to install systemd)
        return [], [plat[1]]
    for m in missing:
        dep_id = m["id"]
        manual = MANUAL_DEPS.get(dep_id, {}).get(family)
        if dep_id == "kopia" and family == "suse" and "tumbleweed" in os_id:
            manual = None    # (in Tumbleweed's own repos)
        if dep_id == "docker-compose" and os_id == "debian" and info.get("VERSION_ID", "").split(".")[0] in ("11", "12"):
            manual = ("Debian " + info.get("VERSION_ID", "") + "'s docker-compose is the old version 1, which Immich "
                      "and newer compose files can't use. Install Docker from Docker's own repository instead "
                      "(docs.docker.com → Install → Debian): it brings docker-compose-plugin (version 2).")
        if dep_id == "zfs" and os_id == "debian":
            manual = ("ZFS on Debian is in the contrib section (off by default) and is built for your kernel: turn on "
                      "contrib in /etc/apt/sources.list (or sources.list.d), then: sudo apt install "
                      "linux-headers-amd64 zfs-dkms zfsutils-linux (OpenZFS suggests the backports version). With "
                      "Secure Boot on, the module has to be enrolled (the installer asks) before it loads.")
        if dep_id == "zfs" and family == "arch":
            kpkg = _running_kernel_pkg()
            if os_id == "manjaro":
                # (Manjaro builds ZFS for its own kernels: linuxXY-zfs, from its repos — not the AUR)
                if kpkg:
                    repo_pkgs += ["zfs-utils", f"{kpkg}-zfs"]
                    continue
                manual = "Manjaro: install zfs-utils and the linuxXY-zfs package that matches your kernel (mhwd-kernel -li)."
            elif kpkg:
                repo_pkgs.append(f"{kpkg}-headers")   # (zfs-dkms builds against them)
        if manual:
            notes.append(manual)
            continue
        if family == "arch" and dep_id in AUR_DEPS:
            aur_pkgs += AUR_DEPS[dep_id].split()
            continue
        if family == "rhel" and dep_id in EPEL_DEPS:
            need_epel = True
        repo_pkgs += m["package"].split()
    repo_pkgs = list(dict.fromkeys(repo_pkgs))

    if need_epel and not _epel_enabled():
        major = (info.get("VERSION_ID", "9").split(".") or ["9"])[0]
        # (EPEL's packages need CRB (CodeReady Builder) — Fedora's EPEL guide: turn it on first)
        # (never stops the install when it can't: some packages don't need it)
        crb = (f"subscription-manager repos --enable codeready-builder-for-rhel-{major}-{os.uname().machine}-rpms"
               if os_id == "rhel" else f"dnf config-manager --set-enabled ol{major}_codeready_builder"
               if os_id == "ol" else "dnf config-manager --set-enabled crb")
        steps.append(["sudo", "sh", "-c", crb + " || true"])
        if info.get("ID", "").lower() == "rhel":
            # Red Hat's own repos don't carry epel-release; Rocky/Alma/CentOS/Oracle do.
            steps.append(["sudo", "dnf", "install", "-y",
                          f"https://dl.fedoraproject.org/pub/epel/epel-release-latest-{major}.noarch.rpm"])
        else:
            steps.append(["sudo", "dnf", "install", "-y", f"oracle-epel-release-el{major}" if os_id == "ol"
                          else "epel-release"])
        notes.insert(0, "Some of these come from EPEL (Extra Packages for Enterprise Linux), so it's turned on "
                     "first — with CRB, which EPEL's packages need.")
    if repo_pkgs:
        if pm_name == "apt" and not apt_lists_fresh():   # refreshed in the last day: no need (and a broken
            steps.append(["sudo", "apt-get", "update"])   # source can't hold up the install: run_admin_steps)
        if pm_name == "pacman":
            # (Arch supports no partial upgrades: installing against an old package list fails (404s) or mixes
            # versions — so the system is brought up to date in the same step; it asks before it does)
            steps.append(["sudo", "pacman", "-Syu", "--needed", *repo_pkgs])
            notes.append("On Arch, installing also updates the whole system (Arch doesn't support installing "
                         "against an old package list) — pacman shows what and asks first.")
        else:
            steps.append([*prefix, *repo_pkgs])
        if any(m["id"] == "cron" for m in missing) and shutil.which("systemctl"):
            steps.append(["sudo", "systemctl", "enable", "--now", CRON_SERVICE.get(family, "cron")])
        if any(m["id"] == "docker" for m in missing) and shutil.which("systemctl") and any("docker" in p for p in repo_pkgs):
            steps.append(["sudo", "systemctl", "enable", "--now", "docker"])
            steps.append(["sudo", "usermod", "-aG", "docker", os.environ.get("USER") or getpass_user()])
            notes.append("⚠️ The last step adds you to the 'docker' group, so Docker works without sudo. That group "
                         "can become root without a password: anything running as you could take over this "
                         "computer. To undo it later: sudo gpasswd -d $USER docker (the app then uses sudo for Docker) — or use "
                         "Podman, which needs no such group.")
    if aur_pkgs:
        helper = aur_helper()
        if helper:
            # AUR helpers refuse to run as root; they call sudo themselves when installing.
            steps.append([helper, "-S", "--needed", *aur_pkgs])
            notes.append(f"{', '.join(aur_pkgs)} come from the AUR and are built with {helper}.")
        else:
            notes.append(f"{', '.join(aur_pkgs)} are in the AUR, not Arch's official repos. Install an "
                         "AUR helper such as paru or yay (or build them with makepkg), then try again.")
    return steps, notes


def _running_kernel_pkg() -> str:
    """Arch family: the package the running kernel comes from (linux, linux-lts, linux612…), or ""."""
    try:   # (the kernel's own record of its package — exact; other packages own module files there too)
        return Path(f"/usr/lib/modules/{os.uname().release}/pkgbase").read_text().strip()
    except OSError:
        return ""


def platform_issue() -> tuple[str, str] | None:
    """A system backupmanager can't fully work on, and what to tell you: ('nosystemd' | 'immutable', text)."""
    info = os_release()
    os_id = info.get("ID", "").lower()
    try:
        init = Path("/proc/1/comm").read_text().strip()
    except OSError:
        init = ""
    if not Path("/run/systemd/system").is_dir() or (init and init != "systemd"):
        return ("nosystemd",
                "This computer doesn't run systemd (it uses OpenRC, runit or similar). You can browse, restore and "
                "run jobs by hand here, but schedules, mounts and alerts are systemd timers and services — they "
                "won't work. Not supported (don't install systemd for it).")
    if os_id in ("nixos", "steamos") or Path("/etc/NIXOS").exists():
        return ("immutable",
                f"{info.get('NAME') or os_id}: the system is built from its own configuration (or rewritten by its "
                "updates), so packages and system files can't be installed from here, and generated scripts expect "
                "/bin/bash and /usr/bin tools. Not supported.")
    if Path("/run/ostree-booted").exists():
        return ("immutable",
                "An image-based system (Fedora Silverblue / Kinoite / Atomic): packages can't be installed from "
                "here — add them with: rpm-ostree install PACKAGES, then restart. Jobs themselves work (/etc and "
                "/usr/local are writable). Partly supported.")
    if shutil.which("transactional-update") and os_id.startswith("opensuse") and \
            not os.access("/usr", os.W_OK) and _ro_root():
        return ("immutable",
                "A transactional system (openSUSE Aeon / MicroOS): packages can't be installed from here — add them "
                "with: sudo transactional-update pkg install PACKAGES, then restart. Partly supported.")
    return None


def _ro_root() -> bool:
    try:
        for ln in Path("/proc/self/mounts").read_text().splitlines():
            f = ln.split()
            if len(f) >= 4 and f[1] == "/":
                return "ro" in f[3].split(",")
    except OSError:
        pass
    return False


def describe_install_plan(steps: list[list[str]]) -> str:
    return "\n".join(shlex.join(c) for c in steps)


def detect_package_manager() -> tuple[str | None, list[str]]:
    if shutil.which("apt-get"):
        return "apt", ["sudo", "apt-get", "install", "-y"]
    if shutil.which("dnf"):
        return "dnf", ["sudo", "dnf", "install", "-y"]
    if shutil.which("pacman"):
        return "pacman", ["sudo", "pacman", "-S", "--needed", "--noconfirm"]
    if shutil.which("zypper"):
        return "zypper", ["sudo", "zypper", "install", "-y"]
    if shutil.which("apk"):
        return "apk", ["sudo", "apk", "add"]
    return None, []


def _dep_plugin_file(dep: dict) -> bool:
    """A dependency that's a plugin of another program (docker compose v2: a file in a cli-plugins folder)."""
    return any(os.path.isfile(os.path.expandvars(os.path.expanduser(f))) for f in dep.get("plugin_files", [])
               if "$" not in os.path.expandvars(f))


def dep_package(dep: dict, pm_name: str | None) -> str:
    """The package to install it from: this distro's own name for it if it has one (Ubuntu's docker-compose-v2),
    else the package manager's."""
    info = os_release()
    ids = [info.get("ID", "")] + info.get("ID_LIKE", "").split()
    return next((dep["packages_distro"][i] for i in ids if i in dep.get("packages_distro", {})),
                dep["packages"].get(pm_name or "apt", dep["id"]))


def dep_installed(dep_id: str) -> bool:
    """Quick yes/no: is a dependency's program there (no version check)."""
    dep = next((d for d in DEPENDENCIES if d["id"] == dep_id), None)
    if not dep:
        return True
    present = [b for b in dep["bins"] if shutil.which(b)]
    if _dep_plugin_file(dep):
        return True
    return len(present) == len(dep["bins"]) if dep.get("require", "any") == "all" else bool(present)


def scan_dependencies(dep_ids: list[str] | None = None) -> list[dict]:
    pm_name, _ = detect_package_manager()
    selected = DEPENDENCIES if dep_ids is None else [d for d in DEPENDENCIES if d["id"] in dep_ids]
    results = []
    for dep in selected:
        present = [b for b in dep["bins"] if shutil.which(b)]
        missing_bins = [b for b in dep["bins"] if b not in present]
        if dep.get("require", "any") == "all":
            installed = not missing_bins
        else:
            installed = bool(present)
        installed = installed or _dep_plugin_file(dep)
        pkg = dep_package(dep, pm_name)

        version_str = ""
        outdated = False
        if installed and (dep.get("min_version") or dep.get("max_version")):
            ver = _installed_version(dep)
            if ver is not None:
                version_str = ".".join(str(x) for x in ver)
                if dep.get("min_version") and ver < dep["min_version"]:
                    outdated = True
                if dep.get("max_version") and ver >= dep["max_version"]:
                    outdated = True
        req_parts = []
        if dep.get("min_version"):
            req_parts.append("≥ " + ".".join(str(x) for x in dep["min_version"]))
        if dep.get("max_version"):
            req_parts.append("< " + ".".join(str(x) for x in dep["max_version"]))
        notes = dep.get("pm_note", {})
        pm_note = notes.get(pm_name or "", notes.get("*", ""))
        family = distro_family()
        if MANUAL_DEPS.get(dep["id"], {}).get(family):
            pm_note = MANUAL_DEPS[dep["id"]][family]
        elif family == "arch" and dep["id"] in AUR_DEPS:
            pkg = AUR_DEPS[dep["id"]]
            pm_note = f"From the AUR ({pkg})" + ("" if aur_helper() else ": needs an AUR helper such as paru or yay.")
        elif family == "rhel" and dep["id"] in EPEL_DEPS:
            pm_note = "From EPEL, which is enabled automatically if needed."

        results.append({
            "id": dep["id"],
            "installed": installed,
            "found_bin": present[0] if present else None,
            "missing_bins": missing_bins if not installed else [],
            "purpose": dep["purpose"],
            "package": pkg,
            "version": version_str,
            "outdated": outdated,
            "min_version": " and ".join(req_parts),
            "upgrade_hint": dep.get("upgrade_hint", ""),
            "pm_note": pm_note,
        })
    return results




# --- Package lists: refresh only when old, and never let a failed refresh stop an install ---
PKG_LISTS_MAX_AGE = 24 * 3600                  # older than this → refresh before installing
PKG_REFRESH_STAMP = CONFIG_DIR / "pkg-lists-refreshed"
_REFRESH_CMDS = (("apt-get", "update"), ("apt", "update"), ("nala", "update"), ("dnf", "makecache"),
                 ("zypper", "refresh"), ("apk", "update"))
PKG_REFRESH_FAILED = (
    "⚠️ Refreshing the package lists didn't fully work. That usually means ONE package source is broken — often a "
    "third-party repository whose signing key expired or whose address is gone. The other sources were refreshed, "
    "so this carries on: the install below uses the lists you have.")


def apt_lists_fresh(max_age: int = PKG_LISTS_MAX_AGE) -> bool:
    """Were apt's package lists refreshed recently (by anyone: apt, nala, the system's daily job, or us)?"""
    lists = Path("/var/lib/apt/lists")
    try:
        if not any(lists.glob("*_Packages*")):
            return False                      # never refreshed (a fresh install / container): refresh first
    except OSError:
        return False
    times = []
    for p in (lists, Path("/var/lib/apt/periodic/update-success-stamp"), PKG_REFRESH_STAMP):
        with contextlib.suppress(OSError):
            times.append(p.stat().st_mtime)
    return bool(times) and time.time() - max(times) < max_age


def is_refresh_step(cmd: list[str]) -> bool:
    c = [x for x in (cmd[1:] if cmd[:1] == ["sudo"] else cmd) if not x.startswith("-")]
    return tuple([os.path.basename(x) for x in c[:1]] + c[1:2]) in _REFRESH_CMDS


def _run_shown(cmd: list[str]) -> tuple[int, list[str]]:
    """Run a command with its output shown as it comes; also return the lines that name a broken source."""
    bad = []
    try:
        p = subprocess.Popen(cmd, stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True, errors="replace")
    except OSError as e:
        print(f"!!! {e}")
        return 127, []
    for line in p.stdout:
        print(line, end="", flush=True)
        if re.match(r"^(E:|Err:|W: .*(NO_PUBKEY|EXPKEYSIG|not signed|Failed to fetch))", line.strip()):
            bad.append(line.strip())
    return p.wait(), bad


def wait_for_enter(prompt: str = "\nPress Enter to return to Backup Manager...") -> None:
    """Ctrl+D is an answer too: uncaught, it ended the whole app before the work was written down."""
    with contextlib.suppress(EOFError):
        input(prompt)


STEPS_STOPPED = "\n!!! Stopped with Ctrl+C; nothing after this was run."


def run_admin_steps(steps: list[list[str]], label: str = ">>> Running:") -> bool:
    """Run root commands in the terminal, in order, stopping at the first one that fails — except a package-list
    refresh: if that fails, say which source is broken and carry on. If an apt install fails and the lists weren't
    refreshed in this run, refresh them and try it once more. Ctrl+C ends the whole run: nothing is tried again and
    no later step starts. True = everything worked."""
    refreshed = False
    ctrl_c = (-signal.SIGINT, 130)      # (how a command ended by Ctrl+C comes back; sudo passes it on)

    def refresh(cmd: list[str]) -> bool:
        """False: stopped with Ctrl+C."""
        nonlocal refreshed
        refreshed = True
        rc, bad = _run_shown(cmd)
        if rc in ctrl_c:
            print(STEPS_STOPPED)
            return False
        with contextlib.suppress(OSError):
            PKG_REFRESH_STAMP.parent.mkdir(parents=True, exist_ok=True)
            PKG_REFRESH_STAMP.touch()        # don't refresh again for a day, worked or not
        if rc != 0:
            print("\n" + PKG_REFRESH_FAILED)
            if bad:
                print("The broken source(s):\n  " + "\n  ".join(dict.fromkeys(bad)))
            print("To fix it later: correct or remove that source (in /etc/apt/sources.list.d/ on Debian / "
                  "Ubuntu), then refresh again.\n", flush=True)
        return True

    for cmd in steps:
        print(f"\n{label} {shlex.join(cmd)}\n", flush=True)
        if is_refresh_step(cmd):
            if not refresh(cmd):
                return False
            continue
        try:
            rc = subprocess.run(cmd).returncode
        except OSError as e:
            print(f"!!! {e}")
            rc = 127
        prog = [os.path.basename(x) for x in cmd[:2]]
        apt_install = "apt-get" in prog and "install" in cmd
        if rc not in (0, *ctrl_c) and apt_install and not refreshed:
            print("\nThat didn't work — the package lists may be out of date. Refreshing them and trying once "
                  "more…\n", flush=True)
            apt = next(x for x in cmd[:2] if os.path.basename(x) == "apt-get")
            up = (["sudo"] if cmd[:1] == ["sudo"] else []) + [apt, "update"]
            print(f"{label} {shlex.join(up)}\n", flush=True)
            if not refresh(up):
                return False
            print(f"\n{label} {shlex.join(cmd)}\n", flush=True)
            try:
                rc = subprocess.run(cmd).returncode
            except OSError:
                rc = 127
        if rc in ctrl_c:
            print(STEPS_STOPPED)
            return False
        if rc != 0:
            print(f"\n!!! That command failed (exit {rc}); stopping here.")
            return False
    return True
