# --- DISCOVERY OF EXISTING BACKUPS ON REMOTES / PATHS ---
DISCOVERY_INCLUDES = [
    "config", "keys/*", "README", "kopia.repository.f", "clonezilla-img",
    "*.tar", "*.tar.gz", "*.tgz", "*.tar.zst", "*.tar.xz", "*.tar.bz2", "*.tar.gpg", "*.tar.*.gpg",
]
TAR_NAME_RE = re.compile(r"^(?P<slug>[A-Za-z0-9_.-]+?)-\d{4}-\d{2}-\d{2}_\d{2}-\d{2}-\d{2}\.(tar|tgz)")


def rclone_remote_info() -> dict[str, dict]:
    if not shutil.which("rclone"):
        return {}
    try:
        res = subprocess.run(["rclone", "config", "dump"], capture_output=True, text=True, timeout=20)
        return json.loads(res.stdout) if res.returncode == 0 else {}
    except Exception:
        return {}




def _rclone_head(path: str, nbytes: int = 400) -> str:
    try:
        res = subprocess.run(["rclone", "cat", "--head", str(nbytes), path],
                             capture_output=True, text=True, timeout=60)
        return res.stdout
    except Exception:
        return ""


LOCAL_SOURCE = "__local__"


def source_location(source: str, path: str) -> str:
    """Combine a scan source (LOCAL_SOURCE or 'remote:') with a folder path inside it."""
    path = (path or "").strip()
    if source == LOCAL_SOURCE:
        p = os.path.expanduser(path or "~")
        return p if os.path.isabs(p) else str(HOME / p)
    if is_rclone_remote(path):
        return path  # a full remote:path was typed; use it as-is
    return source + remote_path(path) if source.endswith(":") else join_location(source, path.strip("/"))


def list_subfolders(source: str, path: str) -> tuple[list[str], str]:
    """Folder names directly inside `path` (local filesystem or an rclone remote)."""
    if source == LOCAL_SOURCE:
        try:
            names = [e.name for e in os.scandir(path or "/") if e.is_dir()]
        except OSError as e:
            return [], e.strerror or str(e)
    else:
        if not shutil.which("rclone"):
            return [], "rclone is not installed"
        try:
            res = subprocess.run(
                ["rclone", "lsf", "--dirs-only", "--max-depth", "1", source_location(source, path)],
                capture_output=True, text=True, timeout=120,
            )
        except subprocess.TimeoutExpired:
            return [], "listing timed out"
        if res.returncode != 0:
            return [], (res.stderr or "listing failed").strip().splitlines()[-1]
        names = [ln.strip().rstrip("/") for ln in res.stdout.splitlines() if ln.strip()]
    return sorted(names, key=lambda n: (n.startswith("."), n.lower())), ""


def list_entries(source: str, path: str) -> tuple[list[tuple[str, bool, str]], str]:
    """Folders and files directly inside `path`: [(name, is a folder, size text)] — folders first."""
    out: list[tuple[str, bool, str]] = []
    if source == LOCAL_SOURCE:
        try:
            for e in os.scandir(path or "/"):
                try:
                    d = e.is_dir()
                    out.append((e.name, d, "" if d else human_size(e.stat().st_size)))
                except OSError:
                    out.append((e.name, False, "?"))
        except OSError as e:
            return [], e.strerror or str(e)
    else:
        if not shutil.which("rclone"):
            return [], "rclone is not installed"
        try:
            res = subprocess.run(["rclone", "lsf", "--max-depth", "1", "--format", "ps", "--separator", "\t",
                                  source_location(source, path)], capture_output=True, text=True, timeout=120)
        except subprocess.TimeoutExpired:
            return [], "listing timed out"
        if res.returncode != 0:
            return [], (res.stderr or "listing failed").strip().splitlines()[-1]
        for ln in res.stdout.splitlines():
            name, _t, size = ln.partition("\t")
            if not name.strip():
                continue
            d = name.endswith("/")
            try:
                sz = "" if d else human_size(int(size))
            except ValueError:
                sz = ""
            out.append((name.rstrip("/"), d, sz))
    return sorted(out, key=lambda x: (not x[1], x[0].startswith("."), x[0].lower())), ""


def parse_ssh_targets(text: str, default_user: str = "", default_port: str = "22") -> list[dict]:
    """'nas.local, pi@raspberrypi, root@10.0.0.5:2222' -> [{"user", "host", "port"}, ...]."""
    targets: list[dict] = []
    seen: set[tuple] = set()
    for token in re.split(r"[,\s]+", text.strip()):
        if not token:
            continue
        user, _, hostport = token.rpartition("@")
        host, port = hostport, default_port
        m = re.fullmatch(r"\[(.+)\](?::(\d+))?", hostport)  # [IPv6]:port
        if m:
            host, port = m.group(1), m.group(2) or default_port
        elif hostport.count(":") == 1:
            h, _, p = hostport.partition(":")
            if p.isdecimal():
                host, port = h, p
        t = {"user": user or default_user, "host": host, "port": str(port)}
        key = (t["user"], t["host"], t["port"])
        if host and key not in seen:
            seen.add(key)
            targets.append(t)
    return targets


def format_ssh_target(t: dict) -> str:
    host = f"[{t['host']}]" if ":" in t["host"] else t["host"]
    port = f":{t['port']}" if str(t["port"]) != "22" else ""
    return f"{t['user']}@{host}{port}"


def default_remote_name(host: str, taken: set[str]) -> str:
    try:
        ipaddress.ip_address(host)
        base = "sftp-" + host.replace(".", "-").replace(":", "-")
    except ValueError:
        base = sanitize_slug(host.split(".")[0]) or "sftp"
    name, n = base, 2
    while name in taken:
        name = f"{base}-{n}"
        n += 1
    return name


def rclone_create_sftp_remote(name: str, host: str, user: str, port: str, key_file: str) -> tuple[bool, str]:
    """Create an SFTP remote non-interactively (rclone config create NAME sftp key=value ...)."""
    if not shutil.which("rclone"):
        return False, "rclone is not installed"
    fh_keep(rclone_config_path(), f"before adding the rclone remote {name}:")
    cmd = ["rclone", "config", "create", name, "sftp", f"host={host}", f"user={user}", f"port={port}"]
    if key_file:
        cmd.append(f"key_file={os.path.expanduser(key_file)}")
    try:
        res = subprocess.run(cmd, capture_output=True, text=True, timeout=60, stdin=subprocess.DEVNULL)
    except subprocess.TimeoutExpired:
        return False, "rclone config create timed out"
    if res.returncode != 0:
        return False, f"rclone config create failed: {(res.stderr or res.stdout).strip()}"
    return True, f"Created remote {name}:"


def borg_repo_for_location(loc: str, state: dict) -> tuple[str, str]:
    """Borg can't speak rclone: map a remote location to a mount path or ssh:// URL."""
    if not is_rclone_remote(loc):
        return loc, ""
    for m in state.get("mounts", []):
        mr = m.get("remote", "")
        if not mr:
            continue
        base = mr if mr.endswith(":") else mr.rstrip("/") + "/"
        if loc == mr or loc.startswith(base):
            rest = loc[len(mr):].lstrip("/")
            return str(Path(m["mount_point"]) / rest), f"via your mount at {m['mount_point']}"
    remote_name, _, path = loc.partition(":")
    info = rclone_remote_info().get(remote_name, {})
    if info.get("type") == "sftp" and info.get("host"):
        user = info.get("user") or os.environ.get("USER", "")
        port = info.get("port") or "22"
        url_path = path if path.startswith("/") else f"/~/{path}"
        return f"ssh://{user}@{info['host']}:{port}{url_path}", "via SSH (the server needs borg installed)"
    return "", "Borg can't read rclone remotes directly — add a Mount for this remote, then scan again"


DISCOVERY_TIMEOUT_SECONDS = 900


def discover_backups(
    location: str,
    state: dict,
    max_depth: int = 5,
    progress: dict | None = None,
    cancel: threading.Event | None = None,
) -> tuple[list[dict], str]:
    """Scan a remote/path for backup repositories.

    `progress` is a dict this function keeps updated (phase, files seen, last path, deadline)
    so the UI can render live feedback; `cancel` aborts the scan when set.
    """
    prog = progress if progress is not None else {}
    if not shutil.which("rclone"):
        return [], "rclone is not installed"
    cmd = ["rclone", "lsf", "-R", "--files-only", "--fast-list", "--max-depth", str(max_depth)]
    for pat in DISCOVERY_INCLUDES:
        cmd += ["--include", pat]
    cmd.append(location)

    prog.update({
        "phase": f"Listing {location}",
        "seen": 0,
        "last": "",
        "deadline": time.monotonic() + DISCOVERY_TIMEOUT_SECONDS,
    })
    try:
        proc = subprocess.Popen(cmd, stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True)
    except OSError as e:
        return [], str(e)

    out_lines: list[str] = []
    err_chunks: list[str] = []

    def read_stdout() -> None:
        assert proc.stdout is not None
        for line in proc.stdout:
            out_lines.append(line)
            prog["seen"] = prog.get("seen", 0) + 1
            prog["last"] = line.strip()

    def read_stderr() -> None:
        assert proc.stderr is not None
        err_chunks.append(proc.stderr.read())

    readers = [threading.Thread(target=read_stdout, daemon=True), threading.Thread(target=read_stderr, daemon=True)]
    for t in readers:
        t.start()
    while proc.poll() is None:
        if cancel is not None and cancel.is_set():
            proc.kill()
            return [], "cancelled"
        if time.monotonic() > prog["deadline"]:
            proc.kill()
            return [], f"scan timed out after {DISCOVERY_TIMEOUT_SECONDS // 60} min (try a sub-path or a smaller depth)"
        time.sleep(0.2)
    for t in readers:
        t.join(timeout=5)
    stdout = "".join(out_lines)
    stderr = "".join(err_chunks)
    if proc.returncode != 0 and not stdout:
        return [], (stderr or "rclone lsf failed").strip().splitlines()[-1]

    # (what it could list is shown, and that the rest couldn't be read is said: never "found 1" as if that were everything)
    unread = ("" if proc.returncode == 0 else "not everything could be read, so a backup may be missing from this list: "
              + (stderr.strip().splitlines() or [f"rclone ended with {proc.returncode}"])[-1])

    files_by_dir: dict[str, set[str]] = {}
    keys_parents: set[str] = set()
    for line in stdout.splitlines():
        rel = line.strip()
        if not rel:
            continue
        d, _, name = rel.rpartition("/")
        files_by_dir.setdefault(d, set()).add(name)
        if d == "keys" or d.endswith("/keys"):
            keys_parents.add(d.rpartition("/")[0] if "/" in d else "")

    remote = is_rclone_remote(location)
    findings: list[dict] = []
    prog["phase"] = f"Identifying backups in {location} ({len(files_by_dir)} folder(s) to check)"
    for d, names in sorted(files_by_dir.items()):
        if cancel is not None and cancel.is_set():
            return findings, "cancelled"
        prog["last"] = d or location
        loc = join_location(location, d)
        default_name = sanitize_slug(Path(d).name if d else location.rstrip(":/").split(":")[-1].split("/")[-1]) or "imported"

        if "config" in names and d in keys_parents:
            findings.append({
                "tool": "restic", "location": loc, "detail": "Restic repository (config + keys/)",
                "import": {"name": default_name, "repo": f"rclone:{loc}" if remote else loc, "import_existing": True},
            })
        elif "config" in names and "README" in names:
            if "borg" in _rclone_head(join_location(loc, "README")).lower():
                repo, note = borg_repo_for_location(loc, state)
                findings.append({
                    "tool": "borg", "location": loc,
                    "detail": f"Borg repository{(' — ' + note) if note else ''}",
                    "import": {"name": default_name, "repo": repo, "import_existing": True} if repo else None,
                })

        if "kopia.repository.f" in names:
            findings.append({
                "tool": "kopia", "location": loc, "detail": "Kopia repository",
                "import": {"name": default_name, "repo": f"rclone:{loc}" if remote else loc, "import_existing": True},
            })

        if "clonezilla-img" in names:
            findings.append({
                "tool": "clonezilla", "location": loc,
                "detail": f"Clonezilla image '{Path(d).name or loc}'",
                "import": {"location": parent_location(loc)},
            })

        tar_groups: dict[str, list[str]] = {}
        foreign_tars = 0
        for n in names:
            if ".tar" not in n and not n.endswith(".tgz"):
                continue
            m = TAR_NAME_RE.match(n)
            if m:
                tar_groups.setdefault(m.group("slug"), []).append(n)
            else:
                foreign_tars += 1
        for slug, files in sorted(tar_groups.items()):
            newest = sorted(files)[-1]
            comp = next((c for c, (ext, _, _) in TAR_COMPRESSION.items() if ext and f".tar{ext}" in newest), "none")
            if newest.endswith(".tgz"):
                comp = "gzip"
            findings.append({
                "tool": "tar", "location": loc,
                "detail": f"{len(files)} '{slug}' archive(s), newest {newest}",
                "import": {"name": slug, "repo": loc, "compression": comp,
                           "encrypt": newest.endswith(".gpg"), "import_existing": True},
            })
        if foreign_tars:
            findings.append({
                "tool": "tar", "location": loc,
                "detail": f"{foreign_tars} other tar archive(s) (naming not from backupmanager — restore manually)",
                "import": None,
            })
    return findings, unread


def scan_clonezilla_location(loc: str) -> tuple[list[dict], str]:
    images: list[dict] = []
    if not is_rclone_remote(loc):
        base = Path(os.path.expanduser(loc))
        try:
            if not base.is_dir():
                return [], "folder does not exist"
            os.listdir(base)      # (glob finds nothing, and no error, in a folder that can't be read)
            markers = sorted(base.glob("*/clonezilla-img"))
        except OSError as e:
            return [], f"couldn't be read: {e.strerror or e}"
        for marker in markers:
            img = marker.parent
            detail = ""
            for f in ("disk", "parts"):
                try:
                    detail = f"{f}: {(img / f).read_text(errors='replace').strip()}"
                    break
                except FileNotFoundError:
                    continue
                except OSError as e:
                    detail = f"{f}: couldn't be read ({e.strerror or e})"
                    break
            images.append({"name": img.name, "location": loc, "detail": detail})
        return images, ""
    if not shutil.which("rclone"):
        return [], "rclone is not installed"
    try:
        res = subprocess.run(
            ["rclone", "lsf", "-R", "--files-only", "--max-depth", "2",
             "--include", "clonezilla-img", "--include", "disk", "--include", "parts", loc],
            capture_output=True, text=True, errors="replace", timeout=300,
        )
    except subprocess.TimeoutExpired:
        return [], "listing it took longer than 5 minutes: not looked through"
    except OSError as e:
        return [], f"rclone couldn't be started: {e.strerror or e}"
    if res.returncode != 0:
        return [], (res.stderr.strip() or "listing failed").splitlines()[-1]
    by_dir: dict[str, set[str]] = {}
    for line in res.stdout.splitlines():
        d, _, name = line.strip().rpartition("/")
        by_dir.setdefault(d, set()).add(name)
    for d, names in sorted(by_dir.items()):
        if "clonezilla-img" not in names or not d:
            continue
        detail = ""
        for f in ("disk", "parts"):
            if f in names:
                detail = f"{f}: {_rclone_head(join_location(loc, f'{d}/{f}'), 200).strip()}"
                break
        images.append({"name": d, "location": loc, "detail": detail})
    return images, ""


# --- ZFS / BTRFS SNAPSHOT HELPERS ---
def remote_file_there(loc: str) -> tuple[bool | None, str]:
    """Is there something called that on the rclone remote? None: couldn't look (and why)."""
    where, _, name = loc.partition(":")
    folder, _, name = name.rstrip("/").rpartition("/")
    rc, out = _run_quiet(["rclone", "lsf", "--max-depth", "1", "--", f"{where}:{folder or ('/' if loc.startswith(where + ':/') else '')}"],
                         timeout=90)
    if rc == 3:      # (rclone: that folder isn't there yet)
        return False, ""
    if rc != 0:
        return None, out.strip()[-600:] or "rclone gave no answer"
    return name in {x.rstrip("/") for x in out.splitlines()}, ""


def snap_send_script(sender: str, dest: str) -> str:
    """Bash: a snapshot's stream to a file or rclone remote. Under NAME.partial until it's whole: a send that's cut off never leaves
    something that looks like a finished copy. Exit code 9: failed, and the partial file couldn't be deleted."""
    d, part = shlex.quote(dest), shlex.quote(dest + ".partial")
    if is_rclone_remote(dest):
        sink, name_it, drop = f"rclone rcat --timeout=30m {part}", f"rclone moveto --timeout=30m {part} {d}", \
            (f"rclone deletefile {part} 2>/dev/null || {{ L=$(rclone lsf {part} 2>/dev/null); R=$?; "      # (3, 4: it isn't there)
             '(( R == 3 || R == 4 )) || { (( R == 0 )) && [[ -z "$L" ]]; }; }')
    else:      # (a whole dataset: for your eyes only)
        sink, name_it, drop = f"(umask 077; cat > {part})", f"mv -n -- {part} {d} && [[ ! -e {part} ]]", f"rm -f -- {part}"
    return (f"set -o pipefail\ntrap : INT      # (Ctrl+C ends the sending; what's left is still tidied up)\n"
            f"{sender} | zstd -T0 -c | {sink} && {name_it} && exit 0\n{drop} || exit 9\nexit 1")


def _priv(cmd: list[str], ok_msg: str) -> tuple[bool, str]:
    res = _run_maybe_sudo(cmd)
    if res.returncode == 0:
        return True, ok_msg
    return False, f"{' '.join(cmd)} failed: {(res.stderr or res.stdout).strip()}"


def scan_zfs_snapshots() -> list[dict]:
    if not shutil.which("zfs"):
        return []
    res = _scan_run(["zfs", "list", "-H", "-t", "snapshot", "-o", "name,used,refer,creation", "-s", "creation"])
    snaps = []
    if res.returncode == 0:
        for line in res.stdout.splitlines():
            parts = line.split("\t")
            if len(parts) >= 4 and "@" in parts[0]:
                snaps.append({
                    "name": parts[0], "dataset": parts[0].split("@", 1)[0],
                    "used": parts[1], "refer": parts[2], "creation": parts[3],
                })
    return snaps


def zfs_snapshot_create(dataset: str, snap_name: str, recursive: bool) -> tuple[bool, str]:
    cmd = ["zfs", "snapshot"] + (["-r"] if recursive else []) + [f"{dataset}@{snap_name}"]
    return _priv(cmd, f"Created snapshot {dataset}@{snap_name}{' (recursive)' if recursive else ''}.")


def _release_rep_holds(snaps: list[str]) -> int:
    """A replication holds its last base here (so another replication of the same dataset can't prune it): letting
    go of those holds — only those — on snapshots you destroy or roll back past. That replication then carries on
    from its bookmark."""
    n = 0
    for s in snaps:
        res = _run_maybe_sudo(["zfs", "holds", "-H", s])
        for line in (res.stdout or "").splitlines() if res.returncode == 0 else []:
            f = line.split("\t")
            if len(f) >= 2 and f[1].startswith(f"{REP_PREFIX}-job-"):
                n += _run_maybe_sudo(["zfs", "release", f[1], s]).returncode == 0
    return n


def _rep_hold_note(n: int, rollback: bool = False) -> str:
    if not n:
        return ""
    return (f" (let go of {n} replication hold(s) — " +
            ("a replication whose base was rolled past stops with advice at its next run)" if rollback else
             "that replication carries on from its bookmark)"))


def zfs_snapshot_destroy(snap: str) -> tuple[bool, str]:
    n = _release_rep_holds([snap])
    ok, msg = _priv(["zfs", "destroy", snap], f"Destroyed {snap}.{_rep_hold_note(n)}")
    return ok, msg if ok or not n else msg + " (its replication hold was already let go)"


def zfs_snapshot_rollback(snap: str) -> tuple[bool, str]:
    # (rollback -r destroys the newer snapshots: the replication holds on those are let go first)
    ds, _, name = snap.partition("@")
    res = _run_maybe_sudo(["zfs", "list", "-H", "-t", "snapshot", "-o", "name", "-s", "createtxg", "-d", "1", ds])
    names = (res.stdout or "").splitlines() if res.returncode == 0 else []   # (names may have spaces)
    newer = names[names.index(snap) + 1:] if snap in names else []
    n = _release_rep_holds(newer)
    ok, msg = _priv(["zfs", "rollback", "-r", snap], f"Rolled back to {snap}.{_rep_hold_note(n, rollback=True)}")
    return ok, msg if ok or not n else msg + f" ({n} replication hold(s) were already let go)"


def zfs_snapshot_clone(snap: str, new_dataset: str) -> tuple[bool, str]:
    return _priv(["zfs", "clone", snap, new_dataset], f"Cloned {snap} to {new_dataset}.")


def scan_btrfs_snapshots(btrfs_mounts: list[dict]) -> list[dict]:
    snaps: list[dict] = []
    seen: set[str] = set()
    for bm in btrfs_mounts:
        if bm["device"] in seen:
            continue
        seen.add(bm["device"])
        res = _run_maybe_sudo(["btrfs", "subvolume", "list", "-s", bm["mountpoint"]])
        if res.returncode != 0:
            snaps.append({
                "error": True, "id": "-", "otime": "-", "root_mount": bm["mountpoint"], "device": bm["device"],
                "path": f"(listing needs root — click Refresh to authenticate: {(res.stderr or '').strip()[:50]})",
            })
            continue
        for line in res.stdout.splitlines():
            m_id = re.search(r"\bID\s+(\d+)", line)
            m_ot = re.search(r"\botime\s+(\S+\s+\S+)", line)
            m_p = re.search(r"\bpath\s+(.+)$", line)
            if m_id and m_p:
                path = m_p.group(1).strip()
                if path.startswith("<FS_TREE>/"):
                    path = path[len("<FS_TREE>/"):]
                snaps.append({
                    "id": m_id.group(1), "otime": m_ot.group(1) if m_ot else "-",
                    "path": path, "root_mount": bm["mountpoint"], "device": bm["device"], "mountpoint": "-",
                })
    return snaps


def btrfs_snapshot_create(source: str, dest_dir: str, name: str, readonly: bool) -> tuple[bool, str]:
    ok_dir, err = _mkdir_maybe_sudo(Path(dest_dir))
    if not ok_dir:
        return False, f"Cannot create {dest_dir}: {err}"
    target = str(Path(dest_dir) / name)
    cmd = ["btrfs", "subvolume", "snapshot"] + (["-r"] if readonly else []) + [source, target]
    return _priv(cmd, f"Created {'read-only ' if readonly else ''}snapshot {target}.")


def btrfs_subvol_delete(path: str) -> tuple[bool, str]:
    return _priv(["btrfs", "subvolume", "delete", path], f"Deleted {path}.")


def btrfs_snapshot_copy(snapshot: str, dest: str) -> tuple[bool, str]:
    ok_dir, err = _mkdir_maybe_sudo(Path(dest).parent)
    if not ok_dir:
        return False, err
    return _priv(["btrfs", "subvolume", "snapshot", snapshot, dest],
                 f"Created writable copy {dest} — swap it in when ready.")


# --- AUTOMATIC SNAPSHOT SCHEDULES (root systemd timers) ---
# Snapshots need root, so these run as system units. The script is installed root-owned
# under /usr/local/lib so a user-writable file is never executed as root.
ROOT_LIB_DIR = Path("/usr/local/lib/backupmanager")
# (root's units start these through /bin/bash, never directly: under SELinux (Fedora, RHEL-family, openSUSE) a script
# here is labelled a library (lib_t), which systemd may not execute — the job would never start, and no alert would
# say so. Run by bash, it's only read.)
_LEGACY_ROOT_LIB_DIR = Path("/usr/local/lib/rclone-tui")


def snapshot_unit_base(job: dict) -> str:
    """Timer/service name. Schedules created before the rename keep their original names."""
    return job.get("unit_base") or f"rclone-tui-snap-{job['name']}"


def _snapshot_lib_dir(base: str) -> Path:
    return _LEGACY_ROOT_LIB_DIR if base.startswith("rclone-tui-") else ROOT_LIB_DIR


def selinux_relabel(path: Path | str, sudo: bool = True) -> None:
    """Fedora/RHEL: a file written via a temp file can keep the wrong SELinux label (e.g. a unit in
    /etc/systemd/system that systemd then refuses to read). restorecon resets the policy default;
    a no-op where SELinux isn't in use (Debian/Ubuntu/Arch)."""
    if not shutil.which("restorecon") or not Path("/sys/fs/selinux/enforce").exists():
        return
    cmd = ["restorecon", "-F", str(path)]
    subprocess.run((["sudo", "-n"] if sudo and os.geteuid() != 0 else []) + cmd, capture_output=True)


# Root's side of every install, as put_file does it for yours: what's sent to it goes into a file of ROOT's beside its place (it went through
# a temporary one of yours: anything running as you could change it in between), flushed, then moved over the old one. (`install` took the old
# one away first and flushed nothing: after a power cut all of root's scripts and units were empty.) The same already there: only flushed.
# $1 = the mode, $2 = the file, $3 = the mode of a folder that has to be made (755). Not run by root (a test): whose it is stays.
ROOT_INSTALL_SH = r"""umask 077; D=$(dirname -- "$2"); fl() { sync -- "$@" 2>/dev/null || sync; }   # (a folder that can't be flushed by itself: everything)
[ -d "$D" ] || { install -d -m "${3:-755}" -- "$D" && fl "$(dirname -- "$D")"; } || exit 1
T=$(mktemp -- "$2.new-XXXXXX") || exit 1
trap 'rm -f -- "$T"' EXIT; trap 'exit 1' HUP INT TERM
cat > "$T" && chmod "$1" -- "$T" && { [ "$(id -u)" != 0 ] || chown 0:0 -- "$T"; } || exit 1
if [ -f "$2" ] && [ ! -L "$2" ] && [ "$(stat -c %a:%u:%g -- "$2")" = "$(stat -c %a:%u:%g -- "$T")" ] && cmp -s -- "$T" "$2"; then
    fl "$2" "$D"; exit 0
fi
sync -- "$T" || exit 1      # (a disk that can't take it: the old one stays)
mv -fT -- "$T" "$2" || exit 1
fl "$D"
"""


def root_install(data: bytes, dest: Path | str, mode: str) -> subprocess.CompletedProcess:
    return subprocess.run(["sudo", "-n", "sh", "-c", ROOT_INSTALL_SH, "install", mode, str(dest)], input=data,
                          capture_output=True)


def root_systemctl(*args: str) -> subprocess.CompletedProcess:
    """Root's units switched on or off (needs cached sudo), and the links that makes on the disk."""
    r = subprocess.run(["sudo", "-n", "systemctl", *args], capture_output=True, text=True)
    flush_units(SYSTEMD_SYSTEM_DIR)
    return r


def _sudo_install_file(content: str, dest: Path, mode: str) -> tuple[bool, str]:
    fh_keep(dest, "", content)
    res = root_install(content.encode("utf-8", "surrogateescape"), dest, mode)
    if res.returncode == 0:
        selinux_relabel(dest)
    return res.returncode == 0, (res.stderr or res.stdout or b"").decode("utf-8", "replace").strip()


# Tiered rotation (like restic's / Borg's): the newest snapshot of each of the last H hours, D days, W weeks and M
# months is kept — e.g. 24,7,4,6 reaches back half a year with ~40 snapshots. Reads NAMES / EPOCHS (oldest first).
SNAPSHOT_CLOCK_DIR = Path("/var/lib/backupmanager/clock")      # (root's: when each schedule last ran, see bm_clock_steady)
TIERS_BASH = r"""declare -A KEPT
if [[ -n "$TIERS" ]]; then
    IFS=, read -r T_H T_D T_W T_M <<<"$TIERS"
    for SPEC in "%Y-%m-%d_%H=${T_H:-0}" "%Y-%m-%d=${T_D:-0}" "%G-%V=${T_W:-0}" "%Y-%m=${T_M:-0}"; do
        FMT="${SPEC%=*}"; CNT=$((10#${SPEC##*=})); LASTK=""; K=0
        for (( j=${#NAMES[@]}-1; j>=0; j-- )); do
            (( K >= CNT )) && break
            CK=$(date -d "@${EPOCHS[$j]}" +"$FMT" 2>/dev/null) || continue
            if [[ "$CK" != "$LASTK" ]]; then KEPT["${NAMES[$j]}"]=1; LASTK="$CK"; K=$((K + 1)); fi
        done
    done
fi
bm_drop() {   # bm_drop INDEX NAME EPOCH → does the rotation remove this snapshot?
    if [[ -n "$TIERS" ]]; then
        [[ -z "${KEPT[$2]:-}" ]] || (( MAX_DAYS > 0 && NOW - $3 > MAX_DAYS * 86400 )); return
    fi
    (( N - $1 > KEEP )) || (( MAX_DAYS > 0 && NOW - $3 > MAX_DAYS * 86400 ))
}"""


def snapshot_tiers(job: dict) -> str:
    """'24,7,4,6' (hourly, daily, weekly, monthly) for a tiered schedule; '' = keep the newest N."""
    t = str(job.get("tiers") or "").replace(" ", "")
    if not re.fullmatch(r"\d{1,6},\d{1,6},\d{1,6},\d{1,6}", t):
        return ""
    nums = [int(x) for x in t.split(",")]          # (written plainly: "08" would be octal in bash)
    return ",".join(map(str, nums)) if any(nums) and max(nums) <= 100000 else ""


def snapshot_rule_text(job: dict) -> str:
    t = snapshot_tiers(job)
    if t:
        h, d, w, m = t.split(",")
        return (f"keep the newest of each of the last {h} hours, {d} days, {w} weeks and {m} months" +
                (f", and none older than {job['max_days']} days" if job.get("max_days") else ""))
    return f"keep the newest {job.get('keep')}" + (f", and none older than {job['max_days']} days"
                                                    if job.get("max_days") else "")


def _snapshot_clock_bash(job: dict) -> str:
    """Before the rotation: "older than N days" counts only when the date can be trusted (one run with the clock a year ahead
    took every snapshot but the newest). The rotation by number goes on."""
    return (CLOCK_BASH.strip() + f'\nif ! bm_clock_steady "{_bash_dq(str(SNAPSHOT_CLOCK_DIR / job["name"]))}" && (( MAX_DAYS > 0 )); then\n'
            '    echo "The date jumped (much later than usual, or back: this computer was off for long, the schedule runs seldom, or the clock is wrong): for 14 days no snapshot goes for its age alone"\n'
            "    MAX_DAYS=0\nfi")


def _snapshot_script(job: dict) -> str:
    slug = job["name"]
    keep = max(1, _int_or(job.get("keep"), 24))
    days = max(0, _int_or(job.get("max_days"), 0))
    # Rotation: keep the newest KEEP automatic snapshots, and also drop any older than MAX_DAYS (0 = no age
    # limit). The newest one always survives. "--prune-only" rotates without taking a new snapshot.
    if job["fs"] == "zfs":
        rflag = "-r" if job.get("recursive") else ""
        return f"""#!/bin/bash
# backupmanager automatic ZFS snapshot job: {slug}
set -o pipefail
DS="{_bash_dq(job['target'])}"
PREFIX="auto-{slug}-"
KEEP={keep}
MAX_DAYS={days}
TIERS="{snapshot_tiers(job)}"   # tiered rotation: hourly,daily,weekly,monthly ('' = keep the newest KEEP)
{outbox_bash("snapshot", job['name'], "Snapshot schedule")}
snap_fail() {{ echo "$1"; bm_outbox "❌ Snapshot schedule {slug} failed on $(uname -n)" 15158332 "$1" fail; exit 1; }}
if [[ "$1" != "--prune-only" ]]; then
    SNAP="$DS@${{PREFIX}}$(date +%Y-%m-%d_%H%M%S)"
    zfs snapshot {rflag} "$SNAP" || snap_fail "Snapshot of $DS failed"
    echo "Created $SNAP"
fi
{_snapshot_clock_bash(job)}
NOW=$(date +%s)
# oldest first: name <tab> creation (epoch)
SNAPS=()
# only this job's snapshots: "auto-<job>-" followed by exactly a timestamp (so job "web" never touches "web-2")
while IFS= LC_ALL=C read -r L; do
    [[ "${{L%%$'\t'*}}" =~ ^"$DS@$PREFIX"[0-9]{{4}}-[0-9]{{2}}-[0-9]{{2}}_[0-9]{{6}}$ ]] && SNAPS+=("$L")
done < <(zfs list -Hp -t snapshot -o name,creation -s creation -d 1 "$DS")
N=${{#SNAPS[@]}}
NAMES=(); EPOCHS=()
for L in "${{SNAPS[@]}}"; do NAMES+=("${{L%%$'\t'*}}"); EPOCHS+=("${{L##*$'\t'}}"); done
{TIERS_BASH}
for (( i=0; i<N-1; i++ )); do
    S="${{NAMES[$i]}}"
    C="${{EPOCHS[$i]}}"
    if bm_drop "$i" "$S" "$C"; then
        if zfs destroy {rflag} "$S"; then echo "Destroyed $S"; else PF=1; fi
    fi
done
[[ -n "${{PF:-}}" ]] && {{ bm_outbox "⚠️ Old snapshots couldn't be removed" 15105570 "The new snapshot was made, but one or more old ones couldn't be deleted (in use, held, or cloned?). They keep using space until that's fixed: see the schedule's log." || true; }}
# the check-in only when everything worked; an old snapshot that couldn't go still makes the run fail
{{ [[ -z "${{PF:-}}" && "$1" != "--prune-only" ]] && bm_outbox "" "" "" ok; }} || true
exit "${{PF:-0}}"
"""
    return f"""#!/bin/bash
# backupmanager automatic Btrfs snapshot job: {slug}
set -o pipefail
SRC="{_bash_dq(job['target'])}"
DEST="{_bash_dq(job['dest_dir'])}"
PREFIX="auto-{slug}-"
KEEP={keep}
MAX_DAYS={days}
TIERS="{snapshot_tiers(job)}"   # tiered rotation: hourly,daily,weekly,monthly ('' = keep the newest KEEP)
{ROOT_DIR_GUARD_BASH}
{outbox_bash("snapshot", job['name'], "Snapshot schedule")}
snap_fail() {{ echo "$1"; bm_outbox "❌ Snapshot schedule {slug} failed on $(uname -n)" 15158332 "$1" fail; exit 1; }}
# from here on: names inside it only (./…), never a path through others' folders
bm_enter_root_dir "$DEST" 755 || snap_fail "Can't use $DEST safely: it must be a folder only root can change (see the log)"
if [[ "$1" != "--prune-only" ]]; then
    NAME="${{PREFIX}}$(date +%Y-%m-%d_%H%M%S)"
    btrfs subvolume snapshot -r "$SRC" "./$NAME" || snap_fail "Snapshot of $SRC failed"
fi
{_snapshot_clock_bash(job)}
NOW=$(date +%s)
# names carry the timestamp, so sorting by name = oldest first
SNAPS=()
while IFS= LC_ALL=C read -r L; do
    [[ "$L" =~ ^"$PREFIX"[0-9]{{4}}-[0-9]{{2}}-[0-9]{{2}}_[0-9]{{6}}$ ]] && SNAPS+=("$L")
done < <(find . -mindepth 1 -maxdepth 1 -type d -name "${{PREFIX}}*" -printf '%f\\n' | sort)
N=${{#SNAPS[@]}}
NAMES=(); EPOCHS=()
for S in "${{SNAPS[@]}}"; do
    TS="${{S#"$PREFIX"}}"
    NAMES+=("$S"); EPOCHS+=("$(date -d "${{TS%_*}} ${{TS:11:2}}:${{TS:13:2}}:${{TS:15:2}}" +%s 2>/dev/null || echo "$NOW")")
done
{TIERS_BASH}
for (( i=0; i<N-1; i++ )); do
    S="${{NAMES[$i]}}"
    C="${{EPOCHS[$i]}}"
    if bm_drop "$i" "$S" "$C"; then
        [[ -L "./$S" ]] || btrfs subvolume delete "./$S" || PF=1
    fi
done
[[ -n "${{PF:-}}" ]] && {{ bm_outbox "⚠️ Old snapshots couldn't be removed" 15105570 "The new snapshot was made, but one or more old ones couldn't be deleted (in use, held, or cloned?). They keep using space until that's fixed: see the schedule's log." || true; }}
# the check-in only when everything worked; an old snapshot that couldn't go still makes the run fail
{{ [[ -z "${{PF:-}}" && "$1" != "--prune-only" ]] && bm_outbox "" "" "" ok; }} || true
exit "${{PF:-0}}"
"""


ROOT_DIR_GUARD_BASH = r"""bm_enter_root_dir() {   # bm_enter_root_dir DIR MODE: work only inside a folder that only root can change
    local WANT AT
    [[ -L "$1" ]] && { echo "$1 is a link — refusing to work through it"; return 1; }
    WANT=$(realpath -m -- "$1") || return 1
    if [[ ! -e "$1" ]]; then mkdir -p -m "$2" -- "$1" || return 1; fi
    cd -P -- "$1" || return 1
    # where it really is now (a folder swapped for a link meanwhile lands somewhere else: refused)
    AT=$(pwd -P); [[ "$AT" == //* ]] && AT="${AT#/}"   # (bash keeps two slashes at the start, as in //home; realpath doesn't)
    [[ "$AT" == "$WANT" ]] || { echo "$1 changed while it was opened — refusing"; return 1; }
    # (a folder your user owns, or one others may write to, could hold links that aim root's deletes elsewhere;
    # an existing folder's permissions are never changed here)
    [[ "$(stat -c %u .)" == 0 ]] || { echo "$1 isn't root's own folder — make it root's (sudo chown root: $1) or pick another"; return 1; }
    [[ -z "$(find . -maxdepth 0 -perm /022)" ]] || { echo "others may write in $1 — make it writable by root only (sudo chmod go-w $1)"; return 1; }
}"""


def btrfs_nested_mounts(target: str) -> list[str]:
    """Btrfs subvolumes mounted inside a folder (openSUSE's @/home, @/var…, Arch / Manjaro's @home): a snapshot of
    the folder doesn't include them."""
    t = os.path.realpath(target).rstrip("/") or "/"
    mps = sorted({mp for mp, _src in btrfs_mount_points()})
    return [m for m in mps if m != t and (m.startswith(t + "/") or (t == "/" and m != "/"))
            and "/.snapshots" not in m + "/"]


def generate_snapshot_job(job: dict) -> tuple[bool, str]:
    # (root's files are named after it: a name with / or .. would write them somewhere else — your settings file is
    # yours, anything running as you could change it; checked before anything uses the name)
    if not SAFE_ID_RE.fullmatch(str(job.get("name") or "")) or not SAFE_ID_RE.fullmatch(snapshot_unit_base(job)):
        return False, (f"Snapshot schedule {job.get('name')!r} not written: its name can only have letters, digits "
                       "and . _ -")
    bad = root_job_problem(job)   # (root's script that deletes snapshots is written from it)
    if bad:
        return False, f"Snapshot schedule {job.get('name')!r} not written: {bad}."
    if job.get("fs") == "btrfs" and job.get("dest_dir"):
        # its runs work only in a folder only root can change: said now, not by a schedule that quietly stops
        try:
            st = os.lstat(job["dest_dir"])
            if os.path.islink(job["dest_dir"]) or st.st_uid != 0 or st.st_mode & 0o022:
                return False, (f"{job['dest_dir']} must be a folder only root can change (root deletes old snapshots "
                               f"there). Make it root's: sudo chown root: {job['dest_dir']} && sudo chmod go-w "
                               f"{job['dest_dir']} — or pick another folder (one that doesn't exist yet is made "
                               "for you).")
        except FileNotFoundError:
            pass
        except OSError:
            pass
    install_outbox()   # a failed run sends an alert, a good one checks in (📮 outbox)
    if "unit_base" not in job:
        # (a schedule from before the rename keeps its own name — written again under a new one, its old timer would
        # go on running the old script next to it, and removing the schedule would never reach it)
        legacy = f"rclone-tui-snap-{job['name']}"
        job["unit_base"] = legacy if Path(f"/etc/systemd/system/{legacy}.timer").exists() else \
            f"backupmanager-snap-{job['name']}"
    base = snapshot_unit_base(job)
    script_dest = _snapshot_lib_dir(base) / f"{base}.sh"
    what = f"{job['fs'].upper()} snapshots of {job['target']}"
    steps = [
        (_snapshot_script(job), script_dest, "0755"),
        (f"""[Unit]
Description=backupmanager: {what}

[Service]
Type=oneshot
ExecStart=/bin/bash {script_dest}
""", Path(f"/etc/systemd/system/{base}.service"), "0644"),
        (f"""[Unit]
Description=Schedule for backupmanager {what}

[Timer]
OnCalendar={oncal_days_out(job['schedule'])}
Persistent=true
RandomizedDelaySec=1m

[Install]
WantedBy=timers.target
""", Path(f"/etc/systemd/system/{base}.timer"), "0644"),
    ]
    for content, dest, mode in steps:
        ok, err = _sudo_install_file(content, dest, mode)
        if not ok:
            return False, f"Could not install {dest}: {err}"
    subprocess.run(["sudo", "-n", "systemctl", "daemon-reload"], capture_output=True)
    res = root_systemctl("enable", "--now", f"{base}.timer")
    if res.returncode != 0:
        return False, f"Installed, but enabling {base}.timer failed: {(res.stderr or res.stdout).strip()}"
    # (a schedule from before the rename that was already written again under the new name — its old timer kept
    # running the old script next to the new one: taken away now that the new one runs)
    legacy = f"rclone-tui-snap-{job['name']}"
    note = ""
    if base != legacy and Path(f"/etc/systemd/system/{legacy}.timer").exists():
        root_systemctl("disable", "--now", f"{legacy}.timer")
        for p in (Path(f"/etc/systemd/system/{legacy}.timer"), Path(f"/etc/systemd/system/{legacy}.service"),
                  _LEGACY_ROOT_LIB_DIR / f"{legacy}.sh"):
            subprocess.run(["sudo", "-n", "rm", "-f", "--", str(p)], capture_output=True)
        subprocess.run(["sudo", "-n", "systemctl", "daemon-reload"], capture_output=True)
        note = f" Its old timer ({legacy}) was removed."
    return True, f"Enabled {base}.timer ({job['schedule']}; {snapshot_rule_text(job)}).{note}"


