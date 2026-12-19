# =============================================================================================
# --- TOOL UPDATES: installed vs distro repo vs upstream, with upgrade warnings ---
# =============================================================================================
TOOL_UPDATE_IDS = ["rclone", "restic", "borg", "kopia", "zfs", "btrfs", "fuse", "inotifywait", "gpg", "ssh",
                   "zstd", "cron", "clonezilla"]
TOOL_LABELS = {"btrfs": "btrfs-progs", "fuse": "FUSE", "inotifywait": "inotify-tools", "gpg": "GnuPG",
               "ssh": "OpenSSH client", "zfs": "ZFS"}
TOOL_VERSION_CMD = {"rclone": ["rclone", "version"], "restic": ["restic", "version"], "kopia": ["kopia", "--version"],
                    "borg": ["borg", "--version"], "zfs": ["zfs", "version"], "btrfs": ["btrfs", "--version"],
                    "gpg": ["gpg", "--version"], "zstd": ["zstd", "--version"], "inotifywait": ["inotifywait", "--help"],
                    "fuse": ["fusermount3", "--version"]}
# Newest release upstream (GitHub "latest release", which skips betas).
UPSTREAM_REPOS = {"rclone": "rclone/rclone", "restic": "restic/restic", "kopia": "kopia/kopia",
                  "borg": "borgbackup/borg", "zfs": "openzfs/zfs"}
TOOL_CHECK_INTERVAL = 24 * 3600


def _quiet_out(cmd: list[str], timeout: int = 10) -> str:
    try:
        r = subprocess.run(cmd, capture_output=True, text=True, errors="replace", timeout=timeout)
        return r.stdout if r.returncode == 0 else ""
    except (OSError, subprocess.TimeoutExpired):
        return ""


_SUBPROCESS_RUN = subprocess.run


def _run_without_terminal(*args, **kw):
    """A command whose output the app reads never gets the app's terminal as its input: rclone with an encrypted
    config (no password stored) waited there for one — the app froze at start, and took your keystrokes. Without a
    terminal it says it needs the password and stops. (Commands you run in the terminal yourself aren't captured.)"""
    if "stdin" not in kw and kw.get("input") is None and (kw.get("capture_output") or kw.get("stdout") is not None):
        kw["stdin"] = subprocess.DEVNULL
    return _SUBPROCESS_RUN(*args, **kw)


subprocess.run = _run_without_terminal



_TIMEOUT_TOOL: bool | None = None


def _has_timeout() -> bool:
    global _TIMEOUT_TOOL
    if _TIMEOUT_TOOL is None:
        _TIMEOUT_TOOL = bool(shutil.which("timeout"))
    return _TIMEOUT_TOOL


def _run_quiet(cmd: list[str], timeout: float = 60, env: dict | None = None, input: str | None = None,
               warned: list | None = None) -> tuple[int, str]:
    """(exit code, what it printed — with its errors when it failed). warned: gets the error lines also when it ended well."""
    run, limit = cmd, timeout
    if cmd[:2] == ["sudo", "-n"] and len(cmd) > 2 and not cmd[2].startswith("-") and "=" not in cmd[2] and _has_timeout():
        # (root's command can't be stopped from here: the time limit did nothing, and the app waited for it. Root's own "timeout" can)
        run, limit = ["sudo", "-n", "timeout", "-k", "5", str(max(1, int(timeout))), *cmd[2:]], timeout + 10
    try:
        res = subprocess.run(run, capture_output=True, text=True, errors="replace", timeout=limit, input=input,
                             env={**os.environ, "LC_ALL": "C", **(env or {})})
        out = res.stdout + ("\n" + res.stderr if res.returncode else "")
        if "systemctl" in cmd[:3] and {"enable", "disable"} & set(cmd[1:4]):      # (the links it made, on the disk too)
            flush_units(SYSTEMD_USER_DIR if "--user" in cmd else SYSTEMD_SYSTEM_DIR)
        if warned is not None:
            warned += res.stderr.splitlines()
        if run is not cmd and res.returncode in (124, 137):
            out += f"\nstopped after {int(timeout)} seconds: it took too long"
        if _DEBUG_HOOK:
            _DEBUG_HOOK(cmd, res.returncode, out if res.returncode else "")
        return res.returncode, out
    except (OSError, subprocess.TimeoutExpired) as e:
        if _DEBUG_HOOK:
            _DEBUG_HOOK(cmd, 127, str(e))
        return 127, str(e)


_DEBUG_HOOK = None   # set once debug_note exists (debug mode: every command is noted)


def _vt(text: str | None) -> tuple[int, ...] | None:
    """Version tuple from '1:2.2.2-0ubuntu9', 'v1.68.2', 'rclone v1.60.1-DEV', 'zfs-2.2.6-pve1'…"""
    if not text:
        return None
    t = re.sub(r"^\d+:", "", text.strip())  # dpkg epoch
    return _parse_version(t)


def _vs(t: tuple[int, ...] | None) -> str:
    return ".".join(map(str, t)) if t else ""


def _segments_cmp(a: str, b: str) -> int:
    """Fallback package-version compare (epoch, then digit/letter runs), roughly rpm/dpkg order."""
    def split(v: str):
        ep, _, rest = v.partition(":") if re.match(r"^\d+:", v) else ("0", "", v)
        return [int(ep)] + [int(x) if x.isdecimal() else x for x in re.findall(r"\d+|[a-zA-Z]+", rest)]
    x, y = split(a), split(b)
    for i, j in zip(x, y):
        if i == j:
            continue
        if isinstance(i, int) != isinstance(j, int):
            return 1 if isinstance(i, int) else -1  # a number sorts after letters
        return 1 if i > j else -1
    return (len(x) > len(y)) - (len(x) < len(y))


def pkg_version_newer(candidate: str, installed: str, pm: str | None) -> bool:
    """True when the package manager would see `candidate` as newer than `installed` (full versions,
    so a Debian rebuild 1.0-1+b5 → 1.0-1+b6 or a security fix -0ubuntu0.1 counts)."""
    if not candidate or not installed or candidate == installed:
        return False
    try:
        if pm == "apt" and shutil.which("dpkg"):
            return subprocess.run(["dpkg", "--compare-versions", candidate, "gt", installed],
                                  capture_output=True, timeout=10).returncode == 0
        if pm == "pacman" and shutil.which("vercmp"):
            out = subprocess.run(["vercmp", candidate, installed], capture_output=True, text=True, timeout=10).stdout
            return int(out.strip() or 0) > 0
    except (OSError, ValueError, subprocess.TimeoutExpired):
        pass
    return _segments_cmp(candidate, installed) > 0


def tool_running_version(tool: str) -> str:
    cmd = TOOL_VERSION_CMD.get(tool)
    if not cmd or not shutil.which(cmd[0]):
        return ""
    rc, out = _run_quiet(cmd, timeout=10)
    for line in out.splitlines():
        if _parse_version(line):
            return _vs(_parse_version(line))
    return ""


def zfs_versions() -> tuple[str, str]:
    """(userland tools, loaded kernel module) from `zfs version`; '' when unknown."""
    if not shutil.which("zfs"):
        return "", ""
    rc, out = _run_quiet(["zfs", "version"], timeout=10)
    tools = kmod = ""
    for line in out.splitlines():
        line = line.strip()
        if line.startswith("zfs-kmod-"):
            kmod = _vs(_vt(line[len("zfs-kmod-"):]))
        elif line.startswith("zfs-"):
            tools = _vs(_vt(line[len("zfs-"):]))
    return tools, kmod


def zfs_boot_pools() -> list[str]:
    """Pools GRUB may boot from (bootfs set, or Ubuntu's bpool): never `zpool upgrade` those blindly."""
    if not shutil.which("zpool"):
        return []
    rc, out = _run_quiet(["zpool", "get", "-H", "-o", "name,value", "bootfs"], timeout=15)
    pools = []
    for line in out.splitlines() if rc == 0 else []:
        f = line.split("\t")
        if len(f) == 2 and (f[1] not in ("-", "") or f[0] == "bpool"):
            pools.append(f[0])
    return pools


def _binary_path(tool: str) -> str:
    dep = DEPENDENCY_BY_ID.get(tool, {})
    for b in dep.get("bins", [tool]):
        w = shutil.which(b)
        if w:
            return w
    return ""


def is_snap(path: str) -> bool:
    return path.startswith("/snap/") or os.path.realpath(path) == "/usr/bin/snap"      # (/snap/bin/x → /usr/bin/snap)


def package_owner(path: str, pm: str | None) -> str:
    """Package that installed this file, or '' for a manually installed binary."""
    if not path or not pm:
        return ""
    cands = list(dict.fromkeys([path, os.path.realpath(path)]))
    if is_snap(path):      # (its link ends at /usr/bin/snap: that's the package snapd's, not this tool's)
        return ""
    base = os.path.basename(path)
    for c in (f"{d}/{base}" for d in ("/usr/bin", "/bin", "/usr/sbin", "/sbin")):
        # (the same file under another name, /bin and /usr/bin — never a package's copy beside the one that runs)
        with contextlib.suppress(OSError):
            if c not in cands and os.path.samefile(c, path):
                cands.append(c)
    for c in cands:
        if pm == "apt":
            rc, out = _run_quiet(["dpkg", "-S", c], timeout=15)
            if rc == 0 and ":" in out:
                return out.split(":", 1)[0].split(",")[0].strip()
        elif pm in ("dnf", "zypper"):
            rc, out = _run_quiet(["rpm", "-qf", "--qf", "%{NAME}\n", c], timeout=15)
            if rc == 0 and out.strip() and "not owned" not in out:
                return out.split()[0]
        elif pm == "pacman":
            rc, out = _run_quiet(["pacman", "-Qqo", c], timeout=15)
            if rc == 0 and out.strip():
                return out.split()[0]
        elif pm == "apk":
            rc, out = _run_quiet(["apk", "info", "--who-owns", c], timeout=15)
            m = re.search(r"is owned by (\S+?)-\d", out)
            if rc == 0 and m:
                return m.group(1)
    return ""


def package_lists_age() -> float | None:
    """Seconds since the package lists were refreshed (apt / dnf cache), None if unknown."""
    paths = {"apt": ["/var/lib/apt/lists"], "dnf": ["/var/cache/dnf", "/var/cache/libdnf5"]}
    pm, _ = detect_package_manager()
    newest = 0.0
    for d in paths.get(pm or "", []):
        try:
            for e in os.scandir(d):
                newest = max(newest, e.stat().st_mtime)
        except OSError:
            continue
    return time.time() - newest if newest else None


def query_installed_and_candidates(pkgs: list[str], pm: str | None) -> dict[str, dict]:
    """{pkg: {'installed': ver, 'candidate': ver, 'foreign': bool}} — read-only, no root needed."""
    out: dict[str, dict] = {p: {"installed": "", "candidate": "", "foreign": False} for p in pkgs}
    if not pkgs or not pm:
        return out
    if pm == "apt":
        rc, txt = _run_quiet(["apt-cache", "policy", *pkgs], timeout=60)
        cur = None
        for line in txt.splitlines():
            if line and not line.startswith(" ") and line.endswith(":"):
                cur = line[:-1].split(":")[0]
            elif cur in out:
                m = re.match(r"\s+(Installed|Candidate):\s+(\S+)", line)
                if m and m.group(2) != "(none)":
                    out[cur]["installed" if m.group(1) == "Installed" else "candidate"] = m.group(2)
    elif pm in ("dnf", "zypper"):
        for pkg in pkgs:
            rc, v = _run_quiet(["rpm", "-q", "--qf", "%{VERSION}-%{RELEASE}", pkg], timeout=15)
            if rc == 0:
                out[pkg]["installed"] = v.strip()
        if pm == "dnf":
            rc, txt = _run_quiet(["dnf", "-q", "repoquery", "--latest-limit=1",
                                  "--qf", "%{name} %{version}-%{release}\n", *pkgs], timeout=180)
            for line in txt.splitlines():
                f = line.split()
                if len(f) == 2 and f[0] in out and (_vt(f[1]) or ()) >= (_vt(out[f[0]]["candidate"]) or ()):
                    out[f[0]]["candidate"] = f[1]
        else:
            for pkg in pkgs:
                rc, txt = _run_quiet(["zypper", "-nq", "info", pkg], timeout=120)
                m = re.search(r"^Version\s*:\s*(\S+)", txt, re.M)
                if m:
                    out[pkg]["candidate"] = m.group(1)
    elif pm == "pacman":
        for pkg in pkgs:
            rc, v = _run_quiet(["pacman", "-Q", pkg], timeout=15)
            if rc == 0 and len(v.split()) >= 2:
                out[pkg]["installed"] = v.split()[1]
            rc, info = _run_quiet(["pacman", "-Si", pkg], timeout=15)
            m = re.search(r"^Version\s*:\s*(\S+)", info, re.M)
            if rc == 0 and m:
                out[pkg]["candidate"] = m.group(1)
            elif out[pkg]["installed"]:
                out[pkg]["foreign"] = True  # AUR or locally built
        # checkupdates (pacman-contrib) syncs a private copy of the databases: fresh and safe.
        if shutil.which("checkupdates"):
            rc, txt = _run_quiet(["checkupdates"], timeout=180)
            for line in txt.splitlines():
                m = re.match(r"(\S+) \S+ -> (\S+)", line)
                if m and m.group(1) in out:
                    out[m.group(1)]["candidate"] = m.group(2)
        helper = aur_helper()
        foreign = [p for p in pkgs if out[p]["foreign"]]
        if helper and foreign:
            rc, txt = _run_quiet([helper, "-Qua"], timeout=180)
            for line in txt.splitlines():
                m = re.match(r"(\S+) \S+ -> (\S+)", line)
                if m and m.group(1) in out:
                    out[m.group(1)]["candidate"] = m.group(2)
    elif pm == "apk":
        for pkg in pkgs:
            rc, txt = _run_quiet(["apk", "policy", pkg], timeout=30)
            vers = re.findall(r"^\s+(\S+):\s*$", txt, re.M)
            if vers:
                out[pkg]["candidate"] = max(vers, key=lambda v: _vt(v) or ())
            rc, txt = _run_quiet(["apk", "info", "-v", pkg], timeout=15)
            m = re.search(rf"^{re.escape(pkg)}-(\d\S*)", txt, re.M)
            if m:
                out[pkg]["installed"] = m.group(1)
    return out


def upstream_latest(tool: str, cache: dict | None = None) -> str:
    """Newest upstream release (cached for a day in `cache`); '' when offline."""
    repo = UPSTREAM_REPOS.get(tool)
    if not repo:
        return ""
    if cache is not None:
        hit = cache.get(tool)
        if hit and 0 <= time.time() - hit[1] < TOOL_CHECK_INTERVAL:
            return hit[0]
    try:
        data = json.loads(_http_get(f"https://api.github.com/repos/{repo}/releases/latest", timeout=10))
        ver = _vs(_vt(data.get("tag_name", "")))
    except Exception:
        return (cache or {}).get(tool, ["", 0])[0]
    if cache is not None and ver:
        cache[tool] = [ver, int(time.time())]
    return ver


def tool_notes(tool: str, row: dict, family: str, ctx: dict) -> list[tuple[str, str]]:
    """Curated upgrade warnings: ('block'|'warn'|'info', text). Only facts that apply to this row."""
    inst, cand, up = _vt(row["installed"]), _vt(row["repo"]), _vt(row["upstream"])
    target = max([t for t in (cand, up) if t] or [inst or ()])
    notes: list[tuple[str, str]] = []
    w = shutil.which(tool) or ""
    if is_snap(w):
        # (a snap is closed off: it can't read hidden folders in your home (rclone's config), root's folders, or mount)
        notes.append(("warn", f"This {tool} is a snap: it can't read hidden folders in your home folder (where its "
                              "settings are) or root's folders, and rclone mount doesn't work in it — scheduled jobs "
                              "fail. Remove the snap (sudo snap remove " + tool + ") and install the .deb "
                              "from the project's site, or the distro's package."))
    if tool == "rclone":
        if inst and inst < (1, 66):
            notes.append(("warn", "backupmanager's two-way sync uses bisync options added in rclone 1.66 "
                                  "(--resync-mode, --conflict-resolve, --recover); older versions fail those jobs. "
                                  "Bisync was overhauled in 1.66, so if a two-way job's log asks for --resync after "
                                  "the update, use Rebuild Two-Way Baseline once."))
        if inst and inst < (1, 76):
            msg = ("rclone before 1.76: Microsoft is retiring the download links older versions use, so OneDrive for "
                   "Business / SharePoint downloads, chunked uploads and server-side copies stop working after "
                   "1 April 2027. 1.76 also fixes security issues, including credential leaks on redirects in the "
                   "swift, netstorage, seafile and ulozto backends.")
            msg += (" It also fixes a sync over SFTP deleting files whose names have control characters"
                    + ("; and before 1.75.2, Seafile could store damaged files after an upload was retried"
                       if inst < (1, 75, 2) else "") + ".")
            hit = sorted({r["type"] for r in ctx.get("remotes", []) if r.get("type") in ("onedrive", "seafile", "sftp")})
            if hit:
                msg += f" You have {', '.join(hit)} remote(s) configured."
            notes.append(("warn" if hit else "info", msg))
        notes.append(("info", "Running mounts and real-time sync jobs keep using the old rclone until they're "
                              "restarted — backupmanager offers to restart them after updating."))
    elif tool == "restic":
        notes.append(("info", "Updating restic is safe for existing repositories: newer versions never convert a "
                              "repository on their own. Don't run `restic migrate upgrade_repo_v2` unless every "
                              "machine using that repository has restic 0.14 or newer — older versions can't read "
                              "version 2 repositories."))
    elif tool == "borg":
        if (cand or target) and (cand or target) >= (2, 0):      # (what would be installed, not what exists upstream)
            notes.append(("block", "Borg 2 is a breaking release: it can't use Borg 1.x repositories (they must be "
                                   "copied over with `borg transfer`) and its commands changed. backupmanager's "
                                   "scripts are written for Borg 1.2–1.4, so stay on 1.x: " + {
                                       "arch": "add `IgnorePkg = borg` to /etc/pacman.conf until you migrate.",
                                       "debian": "Debian/Ubuntu ship Borg 2 separately (borgbackup2 / `borg2`), "
                                                 "so `borgbackup` stays 1.x — don't install borgbackup-is-borgbackup2.",
                                       "fedora": "use `sudo dnf versionlock add borgbackup` (dnf versionlock plugin).",
                                       "rhel": "use `sudo dnf versionlock add borgbackup` (dnf versionlock plugin).",
                                   }.get(family, "hold the package at 1.x.")))
        else:
            notes.append(("info", "Borg 1.x updates are drop-in. Borg 2 (not final yet) will be a breaking release "
                                  "that can't use 1.x repositories — backupmanager will warn before that."))
    elif tool == "kopia":
        notes.append(("info", "Kopia updates are normally seamless and Kopia never upgrades a repository's format by "
                              "itself. If you later run `kopia repository set-parameters --upgrade`, first update every "
                              "client that uses that repository and disconnect the others."))
    elif tool == "zfs":
        tools_v, kmod_v = ctx.get("zfs_tools", ""), ctx.get("zfs_kmod", "")
        if tools_v and kmod_v and _vt(tools_v)[:3] != _vt(kmod_v)[:3] and not (
                family == "debian" and os_release().get("ID") != "debian" and _vt(kmod_v) > _vt(tools_v)):
            notes.append(("warn", f"The ZFS tools ({tools_v}) and the loaded kernel module ({kmod_v}) don't match. "
                                  "After a ZFS update the new module only loads after a reboot; if they still differ "
                                  "after rebooting, the module wasn't rebuilt for your kernel."))
        notes.append(("warn", {
            "arch": "Arch: the ZFS module must be built for your kernel. Update the kernel and zfs-dkms (or zfs-linux) "
                    "together and make sure the DKMS build succeeded before rebooting, or the pools won't import.",
            "debian": ("Debian builds the ZFS module for your kernel (zfs-dkms, from contrib): update the kernel and "
                       "zfs-dkms together and check the build before rebooting." if os_release().get("ID") == "debian"
                       else "Ubuntu ships the ZFS kernel module inside the kernel package and only the tools in "
                       "zfsutils-linux, so the two can differ — for good on a newer (HWE) kernel, where the module is "
                       "newer than the tools: that's expected, not something a reboot fixes."),
            "fedora": "Fedora: new kernels often arrive before OpenZFS supports them. Check the DKMS/kmod build after "
                      "updating, before rebooting.",
            "rhel": "RHEL family: the OpenZFS kmod packages follow the EL kernel; update kernel and zfs together "
                    "and reboot.",
        }.get(family, "Reboot after updating so the kernel module matches the tools.")))
        boot = ctx.get("zfs_boot_pools", [])
        notes.append(("warn", "Never run `zpool upgrade` just because `zpool status` suggests it: new pool features "
                              "can stop older systems importing the pool, and on a pool GRUB boots from they can make the "
                              "machine unbootable. Set `compatibility=grub2` on boot pools."
                              + (f" Boot pool(s) here: {', '.join(boot)}." if boot else "")))
    elif tool == "btrfs":
        notes.append(("info", "btrfs-progs updates are safe for existing filesystems (the kernel does the filesystem "
                              "work). A newer mkfs.btrfs may turn on newer features by default for NEW filesystems, which "
                              "older kernels can't mount."))
    elif tool == "fuse":
        notes.append(("info", "Restart rclone mounts after a FUSE update."))
    if row["kind"] == "manual" and tool not in ("rclone", "restic"):
        notes.append(("info", f"{row['label']} isn't from a package, so your package manager won't update it; "
                              "download the new release from the project's site."))
    if row["kind"] == "pkg" and up and cand and up > cand and family in ("debian", "rhel"):
        notes.append(("info", f"Your distro's version ({row['repo']}) is older than upstream ({row['upstream']}). "
                              "Debian/Ubuntu and RHEL keep versions fixed for a release and back-port security fixes, "
                              "so this is normal and staying on the distro package is the default."))
    return notes


def tool_update_report(state: dict, remotes: list[dict] | None = None,
                       progress=None) -> dict:
    """The versions the Programs page shows. Read-only: no sudo, no installs."""
    family = distro_family()
    pm, _ = detect_package_manager()
    cache = state.setdefault("upstream_versions", {})
    rows: list[dict] = []
    tools = [t for t in TOOL_UPDATE_IDS if _binary_path(t)]
    owners = {}
    for i, t in enumerate(tools):
        if progress:
            progress(f"Checking how {TOOL_LABELS.get(t, t)} was installed ({i + 1}/{len(tools)})…")
        owners[t] = package_owner(_binary_path(t), pm)
    if progress:
        progress("Asking your package manager for available versions…")
    pkg_info = query_installed_and_candidates(sorted({o for o in owners.values() if o}), pm)
    zt, zk = zfs_versions() if "zfs" in tools else ("", "")
    ctx = {"remotes": remotes or [], "zfs_tools": zt, "zfs_kmod": zk,
           "zfs_boot_pools": zfs_boot_pools() if "zfs" in tools else []}
    for t in tools:
        if progress:
            progress(f"Checking {TOOL_LABELS.get(t, t)} upstream…")
        dep = DEPENDENCY_BY_ID.get(t, {})
        path, pkg = _binary_path(t), owners[t]
        info = pkg_info.get(pkg, {}) if pkg else {}
        running = tool_running_version(t)
        installed = info.get("installed") or running
        foreign = bool(info.get("foreign"))
        kind = "snap" if is_snap(path) else "aur" if foreign else ("pkg" if pkg else "manual")
        row = {
            "id": t, "label": TOOL_LABELS.get(t, t), "path": path, "pkg": pkg, "kind": kind,
            "installed": installed, "running": running,
            "repo": info.get("candidate", "") if pkg else "",
            "upstream": upstream_latest(t, cache),
            "source": {"pkg": f"{pm} package {pkg}", "aur": f"AUR package {pkg}",
                       "snap": f"snap {path}", "manual": f"manual binary {path}"}[kind],
        }
        inst_t, repo_t, up_t = _vt(installed), _vt(row["repo"]), _vt(row["upstream"])
        update = None
        if kind in ("pkg", "aur") and pkg_version_newer(row["repo"], installed, pm):
            update = kind
        elif kind == "manual" and t in ("rclone", "restic") and up_t and inst_t and up_t > inst_t:
            update = "self"
        row["update"] = update
        row["notes"] = tool_notes(t, row, family, ctx)
        blocked = any(sev == "block" for sev, _ in row["notes"]) and update is not None
        row["blocked"] = blocked
        mn, mx = dep.get("min_version"), dep.get("max_version")
        if not inst_t:
            row["status"] = "❔ couldn't read its version"
            row["severity"] = 0
        elif inst_t and mn and inst_t < mn:
            fix = (f"distro update to {row['repo']} fixes it" if repo_t and repo_t >= mn else
                   "your distro has nothing new enough — install it from upstream")
            row["status"] = f"⚠️ too old (needs ≥ {_vs(mn)}; {fix})"
            row["severity"] = 2
        elif inst_t and mx and inst_t >= mx:
            row["status"] = f"⛔ unsupported (needs < {_vs(mx)})"
            row["severity"] = 2
        elif blocked:
            row["status"] = f"⛔ update to {row['repo']} would break jobs — hold it"
            row["severity"] = 2
        elif t == "zfs" and zt and zk and _vt(zt)[:3] != _vt(zk)[:3]:
            row["status"] = f"⚠️ tools {zt} ≠ module {zk} (reboot?)"
            row["severity"] = 2
        elif update in ("pkg", "aur"):
            row["status"] = f"⬆️ update available: {row['repo']}"
            row["severity"] = 1
        elif kind == "snap":
            row["status"] = "ℹ️ a snap: its note says what doesn't work in one"
            row["severity"] = 0
        elif update == "self":
            row["status"] = f"⬆️ {row['upstream']} available (self-update)"
            row["severity"] = 1
        elif up_t and inst_t and up_t > inst_t:
            row["status"] = f"ℹ️ up to date for your distro (upstream {row['upstream']})"
            row["severity"] = 0
        else:
            row["status"] = "✅ up to date"
            row["severity"] = 0
        rows.append(row)
    age = package_lists_age()
    return {"rows": rows, "family": family, "pm": pm, "distro": distro_name(), "checked": int(time.time()),
            "lists_age": age}


def rclone_upstream_package_steps(family: str) -> list[list[str]]:
    """Install rclone.org's own .deb/.rpm (stays managed by the package manager)."""
    arch = {"x86_64": "amd64", "aarch64": "arm64", "armv7l": "arm-v7", "i686": "386"}.get(os.uname().machine, "amd64")
    if family == "debian":
        url, inst = f"https://downloads.rclone.org/rclone-current-linux-{arch}.deb", "sudo apt-get install -y"
    elif family in ("fedora", "rhel", "suse"):
        url, inst = (f"https://downloads.rclone.org/rclone-current-linux-{arch}.rpm",
                     # (rclone's rpm isn't signed — zypper refuses it without being told; its checksum is checked first)
                     "sudo zypper -n install --allow-unsigned-rpm" if family == "suse" else "sudo dnf install -y")
    else:
        return []
    ext = url.rsplit(".", 1)[1]
    # the exact release, checked against rclone's published SHA256SUMS before anything is installed as root
    base = "https://downloads.rclone.org"
    return [["bash", "-c",
             f'set -eo pipefail; T=$(mktemp -d); trap \'rm -rf "$T"\' EXIT; '
             f'V=$(curl -fsS {base}/version.txt | awk \'{{print $2}}\'); '
             f'[[ "$V" =~ ^v[0-9.]+$ ]] || {{ echo "Couldn\'t read rclone\'s current version."; exit 1; }}; '
             f'F="rclone-$V-linux-{arch}.{ext}"; '
             f'curl -fL -o "$T/$F" "{base}/$V/$F"; curl -fsS -o "$T/SHA256SUMS" "{base}/$V/SHA256SUMS"; '
             f'(cd "$T" && grep -E " \\*?$F$" SHA256SUMS | sed "s/ \\*/  /" | sha256sum -c -) || '
             f'{{ echo "❌ The download doesn\'t match rclone\'s published checksum — not installed."; exit 1; }}; '
             f'{inst} "$T/$F"']]


def tool_update_plan(rows: list[dict], family: str, pm: str | None,
                     upstream_rclone: bool = False) -> tuple[list[list[str]], list[str]]:
    """Commands (in order) and plain-language notes for updating these rows."""
    steps: list[list[str]] = []
    notes: list[str] = []
    pkgs = [r["pkg"] for r in rows if r.get("update") == "pkg" and not r.get("blocked")]
    held_pkgs = [r["pkg"] for r in rows if r.get("blocked") and r.get("pkg")]
    aur = [r["pkg"] for r in rows if r.get("update") == "aur" and not r.get("blocked")]
    held = [r["label"] for r in rows if r.get("blocked")]
    if held:
        notes.append(f"Not updated because the new version would break your jobs: {', '.join(held)}.")
    if pkgs:
        if pm == "apt":
            steps += [["sudo", "apt-get", "update"], ["sudo", "apt-get", "install", "--only-upgrade", "-y", *pkgs]]
        elif pm == "dnf":
            steps.append(["sudo", "dnf", "upgrade", "-y", *pkgs])
        elif pm == "pacman":
            # Arch doesn't support partial upgrades (-Sy pkg): updating anything means the whole system.
            steps.append(["sudo", "pacman", "-Syu", *(["--ignore", ",".join(held_pkgs)] if held_pkgs else [])])
            notes.append("Arch doesn't support updating single packages (partial upgrades can break the system), "
                         "so this runs a full `pacman -Syu` — it shows the whole list and asks before installing."
                         + (f" {', '.join(held_pkgs)} is skipped with --ignore; to keep it skipped on your own "
                            f"updates too, add `IgnorePkg = {' '.join(held_pkgs)}` to /etc/pacman.conf."
                            if held_pkgs else ""))
        elif pm == "zypper":
            steps.append(["sudo", "zypper", "-n", "update", *pkgs])
        elif pm == "apk":
            steps.append(["sudo", "apk", "upgrade", *pkgs])
    if aur:
        helper = aur_helper()
        if helper:
            steps.append([helper, "-S", "--needed", *aur])
        else:
            notes.append(f"{', '.join(aur)} are AUR packages: update them with your AUR helper.")
    for r in rows:
        if r.get("update") != "self":
            continue
        cmd = [r["path"], "selfupdate" if r["id"] == "rclone" else "self-update"]
        steps.append(cmd if os.access(r["path"], os.W_OK) else ["sudo", *cmd])
    if upstream_rclone:
        up = rclone_upstream_package_steps(family)
        if up:
            steps += up
            notes.append("Installs rclone's own package from rclone.org, replacing your distro's rclone. Your package "
                         "manager still tracks it; re-run this to update it later (the distro won't).")
    return steps, notes


def program_rows(scan: list[dict], report: dict | None, needed: set[str], users: dict[str, list[str]]) -> list[dict]:
    """The Programs page: one row per program, what needs you first. SCAN: what's installed; REPORT: the versions (None: not looked up
    yet); NEEDED: the ones your own jobs use. do: "install" / "update" / "" — what the one button would do with it. tick: safe to be
    ticked for you (needed and missing, or an update without a warning) — never one that has something to read first."""
    vers = {r["id"]: r for r in (report or {}).get("rows", [])}
    out = []
    for d in scan:
        r, need = vers.get(d["id"]), d["id"] in needed
        notes = [f"{'⛔' if sev == 'block' else '⚠️' if sev == 'warn' else 'ℹ️'} {t}" for sev, t in (r or {}).get("notes", [])]
        warned = any(sev in ("warn", "block") for sev, _ in (r or {}).get("notes", []))
        do = ""
        # (a distro whose rclone is too old for the app: rclone.org's own package instead)
        theirs = bool(r and r["id"] == "rclone" and r["kind"] == "pkg" and r["severity"] >= 2 and "upstream" in r["status"]
                      and rclone_upstream_package_steps((report or {}).get("family", "")))
        if not d["installed"]:
            rank, status, do = (0, "❌ Not installed", "install") if need else (3, "➖ Not installed", "install")
        elif r and r.get("blocked"):
            rank, status = 1, "⛔ Don't update yet"
        elif d["outdated"] or (r and r["severity"] >= 2):
            rank, status, do = 0 if need else 1, "⚠️ Read this first", "update" if theirs or r and r.get("update") else ""
        elif r and r.get("update"):
            rank, status, do = 1, "⚠️ Read this first" if warned else "⬆ Update ready", "update"
        else:
            rank, status = 2, "✅ Up to date" if r else "✅ Installed"
        version = ((r or {}).get("installed") or d.get("version") or "") if d["installed"] else ""
        new = ((r or {}).get("repo") if (r or {}).get("update") in ("pkg", "aur") else (r or {}).get("upstream")) or ""
        out.append({"id": d["id"], "label": TOOL_LABELS.get(d["id"], d["id"]), "rank": rank, "status": status, "do": do, "needed": need,
                    "version": f"{version} → {new}" if do == "update" and new else version,
                    "for": ", ".join([u for u in users.get(d["id"], []) if not u.startswith("view-")][:2]) or DEPENDENCY_BY_ID.get(d["id"], {}).get("purpose", ""),
                    "tick": do == "install" and need or do == "update" and not warned and status == "⬆ Update ready",
                    "notes": notes, "dep": d, "tool": r, "theirs": theirs})
    return sorted(out, key=lambda x: (x["rank"], x["label"].lower()))


def program_plan(rows: list[dict], report: dict | None, family: str, pm: str | None) -> tuple[list[list[str]], list[str]]:
    """The commands for all of ROWS at once (missing ones installed, old ones updated), and notes."""
    steps: list[list[str]] = []
    notes: list[str] = []
    missing = [r["dep"] for r in rows if r["do"] == "install"]
    tools = [r["tool"] for r in rows if r["do"] == "update" and r["tool"]]
    if missing:
        steps, notes = install_plan(missing, family)
    if tools:
        held = [t for t in (report or {}).get("rows", []) if t.get("blocked") and t not in tools] if pm == "pacman" else []
        more, said = tool_update_plan(tools + held, family, pm, any(r["theirs"] for r in rows))
        # (Arch: the install brings the whole system up to date already — one run with both, what must be held back still held)
        whole = next((c for c in steps if c[:3] == ["sudo", "pacman", "-Syu"]), None)
        for c in more:
            if whole and c[:3] == whole[:3]:
                whole += c[3:]
            elif c not in steps:
                steps.append(c)
        notes += [n for n in said if n not in notes]
    elif pm == "pacman" and (held := [t["pkg"] for t in (report or {}).get("rows", []) if t.get("blocked") and t.get("pkg")]):
        whole = next((c for c in steps if c[:3] == ["sudo", "pacman", "-Syu"]), None)
        if whole:
            whole += ["--ignore", ",".join(held)]
            notes.append(f"{', '.join(held)} is skipped: its new version would break your jobs.")
    return steps, notes
