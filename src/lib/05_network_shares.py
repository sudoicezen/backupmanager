# =============================================================================================
# --- NETWORK SHARES: fstab editing, SMB/NFS client mounts, Samba shares, NFS exports ---
# =============================================================================================
FSTAB_PATH = Path("/etc/fstab")
FSTAB_OFF = "#bm-off# "            # prefix for entries disabled from backupmanager
FSTAB_TAG = "# backupmanager: "    # comment line placed above entries we add
CRED_DIR = Path("/etc/backupmanager/credentials")
SMB_CONF = Path("/etc/samba/smb.conf")
SMB_SHARES_CONF = Path("/etc/samba/backupmanager-shares.conf")
SMB_INCLUDE_LINE = f"include = {SMB_SHARES_CONF}"
NFS_EXPORTS_FILE = Path("/etc/exports.d/backupmanager.exports")  # exports.d only reads *.exports
SYSTEM_MOUNTPOINTS = {"/", "/boot", "/boot/efi", "/efi", "/usr", "/var", "/home", "none", "swap"}
# (one list for every page: a second one, further down, had replaced it — davfs and sshfs weren't "network" there)
NETWORK_FS = {"cifs", "smb3", "nfs", "nfs4", "sshfs", "fuse.sshfs", "fuse.rclone", "davfs", "9p", "glusterfs", "ceph"}


def fstab_escape(s: str) -> str:
    return s.replace("\\", "\\134").replace(" ", "\\040").replace("\t", "\\011")


def fstab_unescape(s: str) -> str:
    return re.sub(r"\\([0-7]{3})", lambda m: chr(int(m.group(1), 8)), s)


def parse_fstab(text: str) -> list[dict]:
    """Entries with their line index; disabled ones (our #bm-off# prefix) included."""
    out = []
    lines = text.splitlines()
    for i, line in enumerate(lines):
        disabled = line.startswith(FSTAB_OFF)
        body = line[len(FSTAB_OFF):] if disabled else line
        s = body.strip()
        if not s or s.startswith("#"):
            continue
        f = s.split()
        if len(f) < 3:
            continue
        label = ""
        if i > 0 and lines[i - 1].startswith(FSTAB_TAG):
            label = lines[i - 1][len(FSTAB_TAG):].strip()
        out.append({
            "line": i, "disabled": disabled, "label": label,
            "spec": fstab_unescape(f[0]), "file": fstab_unescape(f[1]), "type": f[2],
            "options": f[3] if len(f) > 3 else "defaults",
            "dump": f[4] if len(f) > 4 else "0", "pass": f[5] if len(f) > 5 else "0",
        })
    return out


def fstab_options(opts: str) -> str:
    """Options as fstab needs them: no spaces ("defaults, nofail" lost its nofail, and the disk became one the computer waits
    for at every start)."""
    return re.sub(r"\s*,[\s,]*", ",", (opts or "").strip()).strip(",").replace(" ", "\\040").replace("\t", "\\011")


def fstab_line(e: dict) -> str:
    return "\t".join([fstab_escape(e["spec"]), fstab_escape(e["file"]), e["type"].strip(), fstab_options(e.get("options")) or "defaults",
                      str(e.get("dump", "0")), str(e.get("pass", "0"))])


def fstab_with(text: str, entry: dict | None, replace_line: int | None = None, remove: bool = False,
               disabled: bool | None = None) -> str:
    """New fstab text: add `entry` (replace_line None), replace or remove the entry at replace_line,
    or toggle it. Our label comment above an entry moves/disappears with it."""
    lines = text.splitlines()
    if replace_line is None:
        if lines and lines[-1].strip():
            lines.append("")
        if entry.get("label"):
            lines.append(FSTAB_TAG + entry["label"])
        lines.append(fstab_line(entry))
    else:
        has_tag = replace_line > 0 and lines[replace_line - 1].startswith(FSTAB_TAG)
        if remove:
            del lines[replace_line]
            if has_tag:
                del lines[replace_line - 1]
        else:
            cur = parse_fstab(text)
            old = next((e for e in cur if e["line"] == replace_line), None)
            new = dict(entry or old)
            off = old["disabled"] if disabled is None else disabled
            lines[replace_line] = (FSTAB_OFF if off else "") + fstab_line(new)
            if entry is not None and entry.get("label") is not None:
                if has_tag and not entry["label"]:
                    del lines[replace_line - 1]
                elif has_tag:
                    lines[replace_line - 1] = FSTAB_TAG + entry["label"]
                elif entry["label"]:
                    lines.insert(replace_line, FSTAB_TAG + entry["label"])
    return "\n".join(lines) + "\n"


def fstab_raw() -> str:
    """/etc/fstab as text, read as you (OSError when you may not). A byte that isn't UTF-8 — an old comment — is kept as it is, so
    the same bytes are written back. The one way to read it; read_fstab() also tries sudo."""
    return FSTAB_PATH.read_text(errors="surrogateescape")


def shown_text(s: str) -> str:
    """Text for the screen: a byte that isn't UTF-8 becomes "�"."""
    return s.encode("utf-8", "surrogateescape").decode("utf-8", "replace")


def mounted_targets() -> dict[str, str]:
    """mount point → filesystem type, from /proc/self/mounts."""
    out = {}
    try:
        for line in Path("/proc/self/mounts").read_text(errors="surrogateescape").splitlines():
            f = line.split()
            if len(f) >= 3:
                out[fstab_unescape(f[1])] = f[2]
    except OSError:
        pass
    return out


def _findmnt_verify(text: str) -> tuple[set[str], str]:
    """(errors keyed by mount point, full report) for an fstab text."""
    with tempfile.NamedTemporaryFile("w", delete=False, suffix=".fstab", errors="surrogateescape") as tmp:
        tmp.write(text)
        path = tmp.name
    try:
        rc, out = _run_quiet(["findmnt", "--verify", "--verbose", "--tab-file", path], timeout=30)
    finally:
        os.unlink(path)
    errors, target, bad = set(), "", 0
    for ln in out.splitlines():
        if re.search(r"parse error at line \d+", ln):
            # (first: it starts in the first column too, and was taken for a mount point's name — a line nobody can read was saved
            # as "checked". Counted, without the line's number: an edit above an old one moves it)
            bad += 1
            errors.add(f"a line that can't be read (parse error, number {bad} in the file)")
        elif ln and not ln[0].isspace() and "[" not in ln:
            target = ln.strip()
        elif "[E]" in ln:
            errors.add(f"{target}: {ln.strip()}")
        elif "parse error" in ln.lower() and not ln.strip().startswith("0 parse"):
            errors.add(ln.strip())
    return errors, out.replace(path, "/etc/fstab (new)").strip()


def fstab_verify(text: str, baseline: str | None = None) -> tuple[bool, str]:
    """findmnt --verify on the proposed text. Only errors the change introduces block it: an entry
    that's already broken (say a USB disk that isn't plugged in) mustn't stop every other edit.
    A missing mount point isn't counted — it's created before mounting."""
    if not shutil.which("findmnt"):
        return True, "findmnt not available — skipped the check."
    errors, report = _findmnt_verify(text)
    errors = {e for e in errors if "No such file" not in e and "target does not exist" not in e
              # (a disk that's away: asked about on its own, see fstab_source_problem — here "I agree" couldn't overrule it)
              and "unreachable on boot required source" not in e}
    if baseline is not None:
        old, _ = _findmnt_verify(baseline)
        errors -= old
    if errors:
        return False, "New problems:\n  " + "\n  ".join(sorted(errors)) + "\n\nFull report:\n" + report
    return True, report


def _surely_gone(path: str) -> bool:
    """No such file or folder (a pattern: none that matches). One you may not look at isn't gone."""
    import glob
    if glob.glob(path):
        return False
    try:
        os.stat(os.path.dirname(re.split(r"[*?\[]", path)[0]) if glob.has_magic(path) else path)
    except (FileNotFoundError, NotADirectoryError):
        return True
    except OSError:
        return False
    return glob.has_magic(path)


def fstab_source_problem(e: dict) -> str | None:
    """A local entry that would hang the next boot: what it mounts (a disk, a folder, an image, a pool) isn't there and
    it has no nofail."""
    opts = fstab_options(e["options"]).split(",")
    if e["type"] in NETWORK_FS or e["type"] in ("swap", "tmpfs", "proc", "sysfs", "devpts") \
            or "nofail" in opts or "noauto" in opts or "_netdev" in opts:
        return None
    spec = e["spec"]
    if e["type"] == "zfs":
        rc, out = _run_quiet(["zfs", "list", "-H", "-o", "name", spec], timeout=10) if shutil.which("zfs") else (1, "does not exist")
        found = rc == 0 or not re.search("does not exist|no such pool", out)     # (only a clear no counts)
    elif re.match(r"^(UUID|LABEL|PARTUUID|PARTLABEL)=", spec):
        found = shutil.which("findfs") and _run_quiet(["findfs", spec], timeout=10)[0] == 0
        if not found and Path("/dev/disk").is_dir():
            key, _, val = spec.partition("=")
            found = Path(f"/dev/disk/by-{key.lower()}/{val}").exists()
    elif spec.startswith("/dev/"):
        found = Path(spec).exists()
    elif spec.startswith("/") and not spec.startswith("//"):
        # (a bind mount's folder, a loop file — or a pool's folders, /mnt/a=RW:/mnt/disk*: one that's there is enough to start)
        found = any(not _surely_gone(p) for p in [spec] + [re.sub(r"=[^=/]*$", "", x) for x in spec.split(":")])
    else:
        return None
    if found:
        return None
    return (f"{spec} isn't {'there' if spec.startswith('/') and not spec.startswith('/dev/') else 'connected'} right now. Without 'nofail' in the options the computer would stop at "
            "boot (emergency mode) whenever it's missing — add nofail (or noauto), or connect the disk first.")


def fstab_backups() -> list[Path]:
    return sorted(FSTAB_PATH.parent.glob("fstab.bak-backupmanager-*"), reverse=True)


def read_fstab() -> str | None:
    """/etc/fstab's text (with sudo when it's not readable by you — some hardened systems); None = couldn't read."""
    try:
        return fstab_raw()
    except OSError:
        r = subprocess.run(["sudo", "-n", "cat", str(FSTAB_PATH)], capture_output=True, text=True, errors="surrogateescape")
        return r.stdout if r.returncode == 0 else None


def apply_fstab(new_text: str, based_on: str | None = None, whole_file: bool = False) -> tuple[bool, str]:
    """Verify, back up, install, prune old backups, daemon-reload. Needs cached sudo.
    based_on: the fstab the edit was made from — if /etc/fstab changed since, nothing is written (the edit would
    undo those changes)."""
    current = read_fstab()
    if current is None:
        return False, "Couldn't read /etc/fstab, so nothing was written (an edit can't be made safely without it)."
    # a safety net: an edit adds, changes or removes ONE entry — never most of the file (an edit made from an
    # empty or unreadable copy would otherwise wipe every other mount)
    # compared by their fields (however the line is written: spacing, the two optional last fields, a comment after
    # it); an entry switched off — kept with our #bm-off# prefix — isn't gone: removing a pool may switch off several
    key = lambda e: (e["spec"], e["file"], e["type"], e["options"], e["dump"], e["pass"])  # noqa: E731
    kept = {key(e) for e in parse_fstab(new_text)}
    gone = [e for e in parse_fstab(current) if not e["disabled"] and key(e) not in kept]
    if len(gone) > 1 and not whole_file:   # (whole_file: putting a saved copy back)
        return False, (f"This change would remove {len(gone)} lines of /etc/fstab at once, so nothing was written "
                       "(an edit changes one entry). Reload the page and make the change again.")
    if based_on is not None and current is not None and current != based_on:
        return False, ("/etc/fstab changed since this page read it (another change here, or outside backupmanager), "
                       "so nothing was written — your edit would have undone that. The page shows the current file "
                       "now; make the change again.")
    ok, report = fstab_verify(new_text, current)
    if not ok:
        return False, "findmnt found errors, nothing was changed:\n" + report
    stamp = time.strftime("%Y%m%d-%H%M%S")
    ok, err = _sudo_install_bytes(new_text.encode(errors="surrogateescape"), FSTAB_PATH, 0o644, keep_bak=f".bak-backupmanager-{stamp}")
    if not ok:
        return False, f"Couldn't write /etc/fstab: {err}"
    for old in fstab_backups()[10:]:
        subprocess.run(["sudo", "-n", "rm", "-f", str(old)], capture_output=True)
    subprocess.run(["sudo", "-n", "systemctl", "daemon-reload"], capture_output=True)
    return True, f"Saved /etc/fstab (previous version kept as fstab.bak-backupmanager-{stamp})."


def automount_unit(target: str) -> str:
    rc, out = _run_quiet(["systemd-escape", "-p", "--suffix=automount", target], timeout=10)
    return out.strip() if rc == 0 else ""


def mount_hint(fstype: str, output: str) -> str:
    o = output.lower()
    if fstype in ("cifs", "smb3"):
        for code, hint in (("error(13)", "wrong username or password (or the user may not access this share)"),
                           ("error(2)", "the share name doesn't exist on that server"),
                           ("error(112)", "server unreachable, or it doesn't speak the SMB version chosen — try "
                                          "another 'SMB version'"),
                           ("error(95)", "the server doesn't support the SMB version or options chosen — try "
                                         "another 'SMB version'"),
                           ("error(115)", "the server didn't answer — check its address and that port 445 is open"),
                           ("error(5)", "I/O error — often an old NAS needing a lower SMB version"),
                           ("wrong fs type", "the CIFS tools aren't installed (cifs-utils)")):
            if code in o:
                return hint
    else:
        for code, hint in (("access denied", "the server doesn't export this path to this computer (check the "
                                              "server's /etc/exports client list)"),
                           ("no such file", "that export path doesn't exist on the server"),
                           ("timed out", "the server didn't answer — check its address and firewall (port 2049)"),
                           ("connection refused", "no NFS server is running there"),
                           ("wrong fs type", "the NFS client tools aren't installed")):
            if code in o:
                return hint
    return ""


def test_mount(source: str, fstype: str, options: str, timeout: int = 40) -> tuple[bool, str]:
    """Mount once in a scratch folder and unmount again. Needs cached sudo."""
    opts = ",".join(o for o in options.split(",")
                    if o and not o.startswith("x-systemd") and o not in ("_netdev", "nofail", "noauto", "auto",
                                                                          "user", "users"))
    tmp = f"/run/backupmanager-test-{secrets.token_hex(4)}"
    subprocess.run(["sudo", "-n", "mkdir", "-p", tmp], capture_output=True)
    try:
        rc, out = _run_quiet(["sudo", "-n", "mount", "-t", fstype, "-o", opts or "defaults", source, tmp],
                             timeout=timeout)
        if rc == 0:
            if _run_quiet(["sudo", "-n", "umount", tmp], timeout=30)[0] != 0 and \
                    _run_quiet(["sudo", "-n", "umount", "-l", tmp], timeout=30)[0] != 0:
                return True, f"Connected and mounted successfully, but the test mount couldn't be removed again: sudo umount -l {tmp}"
            return True, "Connected and mounted successfully (test mount removed again)."
        hint = mount_hint(fstype, out)
        return False, (out.strip() or f"mount failed (exit {rc})") + (f"\n\nLikely cause: {hint}." if hint else "")
    finally:
        subprocess.run(["sudo", "-n", "rmdir", tmp], capture_output=True)


def mount_entry_now(e: dict) -> tuple[bool, str]:
    target = e["file"]
    subprocess.run(["sudo", "-n", "mkdir", "-p", target], capture_output=True)
    if "x-systemd.automount" in e["options"].split(","):
        unit = automount_unit(target)
        rc, out = _run_quiet(["sudo", "-n", "systemctl", "start", unit], timeout=30)
        if rc != 0:
            return False, out.strip()
        try:  # touching the folder triggers the automount
            subprocess.run(["ls", target], capture_output=True, timeout=45)
        except subprocess.TimeoutExpired:
            pass
    else:
        rc, out = _run_quiet(["sudo", "-n", "mount", target], timeout=60)
        if rc != 0:
            hint = mount_hint(e["type"], out)
            return False, out.strip() + (f" — likely: {hint}" if hint else "")
    # (with "on first access" the folder itself is a mount already — systemd's, waiting: the server being off read as "Mounted")
    now = mounted_targets()
    if next((now[k] for k in (target.rstrip("/") or "/", os.path.realpath(target)) if k in now), "autofs") != "autofs":
        return True, f"Mounted {e['spec']} at {target}."
    return False, f"{target} isn't mounted (check Live Logs / `journalctl -b` for the mount unit)."


def unmount_entry_now(e: dict) -> tuple[bool, str]:
    rc, out = _run_quiet(["sudo", "-n", "umount", e["file"]], timeout=60)
    if rc != 0 and "target is busy" in out:
        return False, f"{e['file']} is in use (a program has files open there). Close them and try again."
    return rc == 0, (f"Unmounted {e['file']}." if rc == 0 else out.strip())


