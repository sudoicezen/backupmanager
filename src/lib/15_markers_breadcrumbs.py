# --- .sync MARKER IDENTITY ---
# Every .sync marker carries a random id, and backupmanager records ("pins") that id per location
# in CONFIG_DIR/sync-markers/. Syncs and backups only run when the marker that's there is the one
# that was recorded. When a drive or rclone mount drops off, the folder left behind has no marker
# (LOST); a fresh `touch .sync` or a copied marker has the wrong id (REPLACED). Neither is
# recreated automatically: the Lost .sync Markers dialog shows what changed and asks first.
MARKER_PIN_DIR = CONFIG_DIR / "sync-markers"
MARKER_HEADER = ("# backupmanager .sync safety marker: syncs and backups only run while this file is here.\n"
                 "# Don't copy it into other folders. If it's lost, use 'Lost .sync Markers…' in backupmanager.\n")
MARKER_ICONS = {"ok": "✅", "missing": "❌", "lost": "🚫", "replaced": "⛔", "unknown": "⚠️"}
MARKER_WORDS = {"ok": "OK", "missing": "no marker yet", "lost": "LOST", "replaced": "REPLACED",
                "unknown": "couldn't check"}


def _marker_loc(location: str) -> str:
    # Same as bash "${P%/}": one trailing slash removed, so both sides hash the same string.
    # ("nas:/" is an SSH server's top folder, "nas:" your home there: that slash stays)
    return location[:-1] if location.endswith("/") and not location.endswith(":/") else location


def marker_key(location: str) -> str:
    return hashlib.sha256(_marker_loc(location).encode()).hexdigest()[:16]


def marker_pin_path(location: str) -> Path:
    return MARKER_PIN_DIR / marker_key(location)


def parse_marker_text(text: str) -> dict:
    out: dict = {}
    for line in text.splitlines():
        line = line.strip()
        if line and not line.startswith("#") and "=" in line:
            k, _, v = line.partition("=")
            out.setdefault(k.strip(), v.strip())
    return out


def root_pin_path(location: str) -> Path:
    """Root-scheduled syncs keep their own record (root never uses yours); readable by everyone."""
    return ROOT_MARKER_PIN_DIR / marker_key(location)


def read_pin(location: str) -> dict | None:
    for f in (marker_pin_path(location), root_pin_path(location)):   # yours; else one a root run recorded first
        try:
            pin = parse_marker_text(f.read_text(errors="replace"))
        except OSError:
            continue
        if pin.get("id"):
            return pin
    return None


def _root_pin_put(location: str, body: str | None) -> str:
    """Keep root's record the same as yours (only where a root run keeps one). Needs cached sudo; without it root's
    old record stays — the job then stops on a 'replaced' marker (safe) until you save it again: the text returned says so
    ('' = fine)."""
    if not root_pin_path(location).exists():
        return ""
    if body is None:
        ok = subprocess.run(["sudo", "-n", "rm", "-f", "--", str(root_pin_path(location))], capture_output=True).returncode == 0
    else:
        ok = _sudo_install_bytes(body.encode(), root_pin_path(location), 0o644)[0]
    return "" if ok else ("root keeps its own record of this marker, and it couldn't be changed (that needs sudo): the sync root runs "
                          "there stays stopped until you open its ✏️ Edit and save it")


def copy_pins_for_root(locations: list[str]) -> None:
    """A job that root now runs: your records of its .sync markers become root's too (needs cached sudo)."""
    for loc in locations:
        try:
            body = marker_pin_path(loc).read_text()
        except OSError:
            continue
        _sudo_install_bytes(body.encode(), root_pin_path(loc), 0o644)


def write_pin(location: str, info: dict) -> str:
    """Record the marker. Returns what went wrong with root's own record ('' = nothing)."""
    MARKER_PIN_DIR.mkdir(parents=True, exist_ok=True)
    keys = ("id", "created", "generation", "host", "mount", "filesystem", "replaces")
    body = "".join(f"{k}={info[k]}\n" for k in keys if info.get(k))
    body += f"location={_marker_loc(location) or '/'}\npinned={datetime.now().astimezone().isoformat(timespec='seconds')}\n"
    put_file(marker_pin_path(location), body, None)
    return _root_pin_put(location, body)


def forget_pin(location: str) -> None:
    marker_pin_path(location).unlink(missing_ok=True)
    _root_pin_put(location, None)


def _marker_file(location: str) -> str:
    return join_location(location, ".sync") if is_rclone_remote(location) else \
        str(Path(os.path.expanduser(location)) / ".sync")


def read_marker(location: str) -> tuple[str, dict]:
    """('present', fields) / ('absent', {}) / ('unknown', {'error': …}) — never creates anything."""
    if is_ssh_location(location):
        _, path = ssh_location_parts(location)
        rc, out, err = ssh_loc_run(location, f"cat -- {shlex.quote(path.rstrip('/') + '/.sync')}")
        if rc == 0:
            return "present", parse_marker_text(out[:4096])
        if rc in (255, 124, 127):
            return "unknown", {"error": (err.strip().splitlines() or ["ssh failed"])[-1]}
        return "absent", {}
    if is_rclone_remote(location):
        if not shutil.which("rclone"):
            return "unknown", {"error": "rclone is not installed"}
        try:
            res = subprocess.run(["rclone", "cat", _marker_file(location)], capture_output=True, text=True,
                                 timeout=60)
        except subprocess.TimeoutExpired:
            return "unknown", {"error": "the remote didn't answer within 60 s"}
        if res.returncode == 0:
            return "present", parse_marker_text(res.stdout[:4096])
        err = res.stderr.strip()
        if re.search(r"not found|doesn't exist|does not exist|no such file", err, re.I):
            return "absent", {}
        return "unknown", {"error": (err.splitlines() or ["rclone cat failed"])[-1]}
    f = Path(_marker_file(location))
    try:
        if f.is_file():
            with open(f, errors="replace") as fh:
                return "present", parse_marker_text(fh.read(4096))
    except OSError as e:
        return "unknown", {"error": e.strerror or str(e)}
    return "absent", {}


def local_mount_info(location: str) -> tuple[str, str]:
    """(mount point, 'device (fstype)') of the filesystem holding the folder, or the nearest parent
    that exists. A folder on an unplugged drive shows up here as being on / (or /home)."""
    p = Path(os.path.expanduser(location))
    while not p.exists() and p != p.parent:
        p = p.parent
    try:
        p = p.resolve()
    except OSError:
        pass
    mp = p
    while not os.path.ismount(mp) and mp != mp.parent:
        mp = mp.parent
    src = ""
    try:
        for line in Path("/proc/self/mountinfo").read_text(errors="surrogateescape").splitlines():
            parts = line.split()
            if len(parts) > 6 and _decode_proc_mount_path(parts[4]) == str(mp) and "-" in parts:
                i = parts.index("-")
                src = f"{parts[i + 2]} ({parts[i + 1]})"
    except (OSError, IndexError):
        pass
    return str(mp), src


def fstab_mount_points() -> list[str]:
    out = []
    try:
        for line in fstab_raw().splitlines():
            f = line.split()
            if len(f) >= 3 and not f[0].startswith("#") and f[1].startswith("/") and f[2] != "swap":
                out.append(_decode_proc_mount_path(f[1]).rstrip("/") or "/")
    except OSError:
        pass
    return out


def _is_under(path: str, root: str) -> bool:
    root = root.rstrip("/") or "/"
    return root != "/" and (path == root or path.startswith(root + "/"))


def drive_looks_away(folder: str) -> bool:
    """Is this the empty folder a disk that isn't plugged in leaves behind? Only in the usual places for disks, or on a line of
    /etc/fstab. What counts is the nearest mount point above it: an empty folder ON a mounted drive is just a new folder."""
    path = os.path.abspath(os.path.expanduser(folder))
    top = path
    while not os.path.ismount(top):
        top = os.path.dirname(top)
    if any(_is_under(path, mp) and not _is_under(top, mp) for mp in fstab_mount_points()):
        return True
    return bool(re.match(r"^/(mnt|media|run/media)/", path + "/")) and \
        top in ("/", "/mnt", "/media", "/run", "/run/media") and _empty_dir(path)


def unmounted_drive_problem(location: str, mounts: list[dict] | None = None,
                            pin: dict | None = None) -> str | None:
    """Why this local folder looks like it's sitting where a drive or mount should be, or None."""
    if is_remote_location(location):
        return None
    path = os.path.abspath(os.path.expanduser(location))
    for m in mounts or []:
        mp = (m.get("mount_point") or "").rstrip("/")
        if mp and _is_under(path, mp) and not os.path.ismount(mp):
            return (f"{path} is inside the rclone mount {mp} ({m.get('remote', 'remote')}), which isn't "
                    "mounted right now.")
    for mp in fstab_mount_points():
        if _is_under(path, mp) and not os.path.ismount(mp):
            return f"{path} is on {mp} (from /etc/fstab), which isn't mounted right now."
    parts = Path(path).parts
    drive = None
    if len(parts) >= 3 and parts[1] == "media":
        drive = Path(*parts[:3]) if os.path.ismount(Path(*parts[:3])) or len(parts) < 4 else Path(*parts[:4])
    elif len(parts) >= 5 and parts[1] == "run" and parts[2] == "media":
        drive = Path(*parts[:5])
    elif len(parts) >= 3 and parts[1] == "mnt":
        drive = Path(*parts[:3])
    if drive and not os.path.ismount(drive):
        try:
            empty = not drive.is_dir() or not any(drive.iterdir())
        except OSError:
            empty = True
        if empty:
            return f"Nothing is mounted at {drive} (it's {'empty' if drive.is_dir() else 'missing'})."
    if pin and pin.get("mount"):
        mp, src = local_mount_info(path)
        if mp != pin["mount"]:
            was = pin.get("filesystem") or "a filesystem"
            return (f"When its marker was made, {path} was on {was} mounted at {pin['mount']}; now it's on "
                    f"{src or 'the filesystem'} at {mp}. The drive or mount that holds it is probably offline.")
    return None


def new_marker_info(location: str, generation: int = 1) -> dict:
    info = {"id": secrets.token_hex(8), "created": datetime.now().astimezone().isoformat(timespec="seconds"),
            "generation": str(generation), "host": socket.gethostname(),
            "location": _marker_loc(location) or "/"}
    if not is_remote_location(location):
        info["mount"], info["filesystem"] = local_mount_info(location)
    return info


def write_marker(location: str, info: dict) -> tuple[bool, str]:
    text = MARKER_HEADER + "".join(f"{k}={info[k]}\n" for k in ("id", "created", "generation", "host", "location")
                                   if info.get(k))
    if is_ssh_location(location):
        _, path = ssh_location_parts(location)
        rc, out, err = ssh_loc_run(location, f"cat > {shlex.quote(path.rstrip('/') + '/.sync')}", input_text=text)
        return rc == 0, (err.strip().splitlines() or [""])[-1]
    if is_rclone_remote(location):
        if not shutil.which("rclone"):
            return False, "rclone is not installed"
        try:
            res = subprocess.run(["rclone", "rcat", _marker_file(location)], input=text, capture_output=True,
                                 text=True, timeout=120)
        except subprocess.TimeoutExpired:
            return False, "the remote didn't answer"
        if res.returncode != 0:
            return False, ((res.stderr or res.stdout).strip().splitlines() or ["rclone rcat failed"])[-1]
        return True, ""
    try:
        f = Path(_marker_file(location))
        write_flushed(f, text)  # never creates the folder itself, nor another file beside it (your folder: a sync may be looking)
        fsync_folder(f.parent)
        return True, ""
    except OSError as e:
        return False, e.strerror or str(e)


def marker_status(location: str, upgrade: bool = False) -> dict:
    """state: ok / missing (never set up) / lost (recorded marker gone) / replaced (different marker)
    / unknown. With upgrade=True a marker that's present but not recorded yet is recorded, and an
    empty .sync from an older version gets an id first — its being there shows the folder is real."""
    pin = read_pin(location)
    present, marker = read_marker(location)
    res = {"location": location, "pin": pin, "marker": marker, "upgraded": False}
    if present == "unknown":
        res["state"] = "unknown"
    elif present == "absent":
        res["state"] = "lost" if pin else "missing"
    elif pin:
        res["state"] = "ok" if marker.get("id") == pin["id"] else "replaced"
    else:
        res["state"] = "ok"
        if upgrade:
            if marker.get("id"):
                write_pin(location, marker)
            else:
                info = new_marker_info(location)
                ok, _ = write_marker(location, info)
                if ok:
                    write_pin(location, info)
                    res["upgraded"] = True
    return res


def check_markers(locations: list[str], upgrade: bool = False, timeout: float = 25.0,
                  progress=None) -> dict[str, dict]:
    """marker_status for many locations at once. A location that doesn't answer in time (a hung
    rclone mount, a slow remote) is reported as 'unknown' instead of holding up the rest. Daemon
    threads, so a check stuck on a frozen mount can't stop the app from quitting."""
    import queue
    locs = list(dict.fromkeys(locations))
    out: dict[str, dict] = {}
    results: "queue.Queue[tuple[str, dict]]" = queue.Queue()

    def one(loc: str) -> None:
        try:
            results.put((loc, marker_status(loc, upgrade)))
        except Exception as e:  # noqa: BLE001 — one bad location mustn't hide the others
            results.put((loc, {"location": loc, "state": "unknown", "pin": read_pin(loc),
                               "marker": {"error": str(e)}, "upgraded": False}))

    for loc in locs:
        threading.Thread(target=one, args=(loc,), daemon=True, name="marker-check").start()
    deadline = time.monotonic() + timeout
    while len(out) < len(locs):
        left = deadline - time.monotonic()
        if left <= 0:
            break
        try:
            loc, st = results.get(timeout=left)
        except queue.Empty:
            break
        out[loc] = st
        if progress:
            progress(len(out), len(locs), loc)
    for loc in locs:
        if loc not in out:
            out[loc] = {"location": loc, "state": "unknown", "pin": read_pin(loc), "upgraded": False,
                        "marker": {"error": f"no answer within {int(timeout)} s (hung mount or slow remote?)"}}
    return out


def marker_problem_text(st: dict) -> str:
    pin = st.get("pin") or {}
    if st["state"] == "lost":
        return (f"the .sync marker recorded here (made {pin.get('created', '?')}) is gone: the drive or "
                "mount may be offline, or the folder was replaced")
    if st["state"] == "replaced":
        found = st["marker"].get("id") or "a plain .sync with no id"
        return f"the .sync here ({found}) isn't the one recorded ({pin.get('id', '?')})"
    if st["state"] == "unknown":
        return "couldn't check: " + st["marker"].get("error", "unreachable")
    return "no .sync marker"


def sync_source_problem(source: str, mode: str, root: bool = False) -> str | None:
    """Path 1 of a one-way / copy sync on this computer: it must exist, and a mirror's must not be empty — an empty
    or mistyped Path 1 would make the mirror delete everything in Path 2. (Remote Path 1s are checked when the job
    runs: no .sync marker there = it doesn't run. The same for a folder closed to you that root's own job may read.)"""
    if is_rclone_remote(source) or is_ssh_location(source):
        return None
    p = Path(os.path.expanduser(source))
    look = path_look(source)
    if look == "?":
        return None if root else cant_look_text(source) + "."
    if look != "dir":
        return (f"Path 1 ({source}) doesn't exist. Check the spelling — backupmanager won't create it, because an "
                "empty Path 1 would make the sync delete everything in Path 2.")
    if mode == "oneway":
        try:
            real = [x for x in os.listdir(p) if x not in (".sync", CRUMB_NAME)]
        except OSError:
            return None
        if not real:
            return (f"Path 1 ({source}) is empty — a mirror would delete everything in Path 2. Put the files in it "
                    "first, or use Copy mode (it never deletes).")
    return None


def _remote_folder_problem(location: str, make: bool = False) -> str:
    """Why an rclone folder can't get a marker now ('' = it's there). make: it's made first."""
    cmd = ["rclone", "mkdir", location] if make else ["rclone", "lsf", "--max-depth", "1", location]
    try:
        rc = subprocess.run(cmd, capture_output=True, timeout=120).returncode
    except subprocess.TimeoutExpired:
        return "the remote didn't answer"
    except OSError as e:
        return f"rclone couldn't be started ({e.strerror or e})"
    return "" if make or rc == 0 else "the folder doesn't exist on the remote (or it's unreachable)"


def ensure_sync_marker(location: str, mounts: list[dict] | None = None,
                       create_folder: bool = True) -> tuple[bool, str]:
    """Put a new .sync marker in a folder that has never had one. Refuses when a recorded marker
    went missing or was replaced, or when the folder looks like an unmounted drive's mount point."""
    st = marker_status(location, upgrade=True)
    if st["state"] == "ok":
        return True, ""
    if st["state"] in ("lost", "replaced", "unknown"):
        extra = "" if st["state"] == "unknown" else \
            " Not recreating it: check the drive/mount, then use 🧷 .sync Markers (Enter on the job)."
        return False, marker_problem_text(st) + "." + extra
    problem = unmounted_drive_problem(location, mounts)
    if problem:
        return False, problem + " Mount it first."
    if is_ssh_location(location):
        _, path = ssh_location_parts(location)
        cmd = f"mkdir -p {shlex.quote(path)}" if create_folder else f"test -d {shlex.quote(path)}"
        if ssh_loc_run(location, cmd)[0] != 0:
            return False, "the folder doesn't exist on that host (or it can't be reached with your SSH key)"
    elif is_rclone_remote(location):
        problem = _remote_folder_problem(location, make=create_folder)
        if problem:
            return False, problem
    else:
        p = Path(os.path.expanduser(location))
        if not p.is_dir():
            if not create_folder:
                return False, "the folder doesn't exist"
            try:
                p.mkdir(parents=True, exist_ok=True)
            except OSError as e:
                return False, e.strerror or str(e)
    info = new_marker_info(location)
    ok, err = write_marker(location, info)
    if ok:
        write_pin(location, info)
    return ok, err


def reestablish_marker(location: str, mounts: list[dict] | None = None,
                       allow_moved: bool = False) -> tuple[bool, str]:
    """Replace a LOST/REPLACED marker with a new one (next generation). Never creates the folder. (True, text): made, but
    root's record of it wasn't changed."""
    pin = read_pin(location) or {}
    if not allow_moved:
        problem = unmounted_drive_problem(location, mounts, pin)
        if problem:
            return False, problem
    if is_ssh_location(location):
        if ssh_loc_run(location, f"test -d {shlex.quote(ssh_location_parts(location)[1])}")[0] != 0:
            return False, "the folder doesn't exist on that host (or it's unreachable)"
    elif is_rclone_remote(location):
        problem = _remote_folder_problem(location)
        if problem:
            return False, problem
    elif (look := path_look(location)) != "dir":
        return False, "you can't look into the folder (only another user may)" if look == "?" else "the folder doesn't exist"
    try:
        gen = int(pin.get("generation", "1")) + 1 if pin else 1
    except ValueError:
        gen = 2
    info = new_marker_info(location, gen)
    if pin.get("id"):
        info["replaces"] = pin["id"]
    ok, err = write_marker(location, info)
    if ok:
        err = write_pin(location, info)
    return ok, err


def markers_after_restore(state: dict, places: list[str]) -> dict:
    """Files were brought back to where they were (places: the folders or files, all of it, ended well). Backups leave the .sync marker out,
    so a folder that was gone has none now, and every job on it refuses. → {"put": its own marker can go back, "ask": a mirror or two-way
    sync uses it (it would delete on the other side what the backup didn't have), "part": only some of the folder came back}."""
    out: dict[str, list[str]] = {"put": [], "ask": [], "part": []}
    tidy = lambda p: os.path.realpath(os.path.expanduser(p)).rstrip("/") or "/"        # noqa: E731
    back = [tidy(p) for p in places]
    for loc in marker_locations(state):
        if not loc or is_remote_location(loc):
            continue
        p, pin = tidy(loc), read_pin(loc)
        whole = any(p == b or b == "/" or p.startswith(b + "/") for b in back)
        if not pin or not (whole or any(b.startswith(p + "/") for b in back)) or not os.path.isdir(p) or \
                read_marker(loc)[0] != "absent" or unmounted_drive_problem(loc, state.get("mounts", []), pin):
            continue
        try:
            if not any(x not in (".sync", CRUMB_NAME) for x in os.listdir(p)):
                continue
        except OSError:      # (closed to you: root's job goes by it, and only root sees what's in it)
            whole = False
        # (the same folder under another name - ~/Docs, a link, a slash at the end - has the same marker)
        deletes = any(p == tidy(x) for j in state.get("syncs", []) if (mode := j.get("mode", "oneway")) in ("oneway", "bisync")
                      for x in (j["source"], *(sync_dests(j) if mode == "bisync" else ())) if not is_remote_location(x))
        if any(restore_overlap(n["places"], [p]) for n in kit_restore_left()):      # (the restore script put it away: files may still be half)
            whole = False
        out["part" if not whole else "ask" if deletes else "put"].append(loc)
    return out


def marker_put_back(location: str) -> tuple[bool, str]:
    """The recorded marker itself, back in its folder. Never over one that's there."""
    pin = read_pin(location)
    if not pin:
        return False, "no marker was recorded for it"
    if read_marker(location)[0] != "absent":
        return True, ""
    ok, why = write_marker(location, pin)
    if not ok and os.path.isdir(os.path.expanduser(location)) and "denied" in why.lower():
        why += " (the folder belongs to another user)"
    return ok, why


def marker_diagnostics(location: str, mounts: list[dict] | None = None, st: dict | None = None) -> list[str]:
    st = st or marker_status(location)
    pin = st.get("pin") or {}
    lines = []
    if pin:
        where = f" on {pin['filesystem']} at {pin['mount']}" if pin.get("mount") else ""
        lines.append(f"Recorded marker: made {pin.get('created', '?')} by host '{pin.get('host', '?')}'{where} "
                     f"(generation {pin.get('generation', '1')}).")
    if st["state"] == "lost":
        lines.append("Now: there's no .sync file here.")
    elif st["state"] == "replaced":
        m = st["marker"]
        lines.append(f"Now: a different .sync — " + (f"made {m.get('created', '?')} on {m.get('host', '?')}"
                                                     if m.get("id") else "an empty one (someone ran touch .sync?)"))
    if is_ssh_location(location):
        rc, out, _ = ssh_loc_run(location, f"ls -A {shlex.quote(ssh_location_parts(location)[1])}")
        n = len([x for x in out.splitlines() if x.strip() and x.strip() != ".sync"])
        lines.append(f"Folder on host: {n} item(s) at the top level." if rc == 0 else "Folder on host: not found or unreachable.")
    elif is_rclone_remote(location):
        try:
            res = subprocess.run(["rclone", "lsf", "--max-depth", "1", location], capture_output=True, text=True,
                                 timeout=60)
            n = len([x for x in res.stdout.splitlines() if x.strip() and x.strip() != ".sync"])
            lines.append(f"Remote folder: {n} item(s) at the top level." if res.returncode == 0
                         else "Remote folder: not found or unreachable.")
        except subprocess.TimeoutExpired:
            lines.append("Remote folder: didn't answer.")
    else:
        p = Path(os.path.expanduser(location))
        try:
            if p.is_dir():
                n = len([x for x in p.iterdir() if x.name != ".sync"])
                lines.append(f"Folder: {n} item(s) at the top level." + (" ⚠️ It's EMPTY." if n == 0 else ""))
            else:
                lines.append("Folder: doesn't exist.")
        except OSError as e:
            lines.append(f"Folder: can't be read ({e.strerror or e}).")
        mp, src = local_mount_info(location)
        lines.append(f"Filesystem now: {src or '?'} mounted at {mp}.")
    return lines


def marker_locations(state: dict) -> dict[str, list[str]]:
    """Every location that needs a .sync marker → what uses it."""
    uses: dict[str, list[str]] = {}
    for j in state.get("syncs", []):
        name = j.get("label") or j["id"]
        uses.setdefault(j["source"], []).append(f"sync '{name}' (Path 1)")
        for d in sync_dests(j):
            uses.setdefault(d, []).append(f"sync '{name}' (Path 2)")
    for j in state.get("restic_jobs", []):
        for src in job_sources(j):
            uses.setdefault(src, []).append(f"Restic backup '{j.get('name')}'")
    for j in state.get("backup_jobs", []):
        label = BACKUP_ENGINES.get(j.get("engine"), {}).get("label", j.get("engine", "backup"))
        for src in job_sources(j):
            uses.setdefault(src, []).append(f"{label} backup '{j.get('name')}'")
    return uses


def job_marker_locations(kind: str, job: dict) -> list[str]:
    """The folders whose .sync marker this job needs (a sync: both sides; a backup: its source folders)."""
    if kind == "sync":
        return list(dict.fromkeys([job.get("source", "")] + list(sync_dests(job))))
    if kind in ("restic", "borg", "kopia", "tar"):
        return list(dict.fromkeys(job_sources(job)))
    return []


MARKER_NEVER_TEXT = "this folder has never had a .sync marker, so the jobs using it don't run"


def marker_repair_items(state: dict, locs: list[str], checked: dict[str, dict],
                        include_missing: bool = True) -> list[dict]:
    """The locations that need a marker made (never had one) or re-established (lost / replaced), with what the
    user should check first: who uses it, what's in the folder now, an unplugged drive, one-way mirrors."""
    uses, mounts = marker_locations(state), state.get("mounts", [])
    want = ("lost", "replaced") + (("missing",) if include_missing else ())
    out = []
    for loc in dict.fromkeys(locs):
        st = checked.get(loc) or {"state": "unknown", "marker": {}}
        if st["state"] not in want:
            continue
        out.append({"location": loc, "state": st["state"], "uses": uses.get(loc, []),
                    "why": MARKER_NEVER_TEXT if st["state"] == "missing" else marker_problem_text(st),
                    "diag": marker_diagnostics(loc, mounts, st),
                    "problem": unmounted_drive_problem(loc, mounts, st.get("pin")),
                    "oneway": oneway_jobs_from(state, loc)})
    return out


def marker_doctor_rows(state: dict, timeout: float = 20.0) -> list[tuple[str, str, dict, str, str]]:
    """For the Setup Doctor: (severity, kind, job, problem, fix) for every job whose .sync marker is missing,
    lost or replaced — such a job doesn't run until it's sorted out."""
    jobs = [(k, j) for k, j in all_jobs(state) if job_marker_locations(k, j)]
    locs = [loc for _k, j in jobs for loc in job_marker_locations(_k, j)
            if loc and (shutil.which("rclone") or not is_rclone_remote(loc))]
    if not locs:
        return []
    checked = check_markers(locs, upgrade=False, timeout=timeout)
    out = []
    for kind, job in jobs:
        for loc in job_marker_locations(kind, job):
            s = (checked.get(loc) or {}).get("state")
            if s == "missing":
                out.append(("❌", kind, job, f"{loc} has no .sync marker — this job won't run",
                            "Check the folder, then make the marker"))
            elif s in ("lost", "replaced"):
                out.append(("❌", kind, job, f"{loc}: {marker_problem_text(checked[loc])} — this job won't run",
                            "Check the drive / folder, then re-establish the marker"))
    return out


def oneway_jobs_from(state: dict, location: str) -> list[str]:
    """One-way sync jobs that would mirror this location over their Path 2."""
    return [j.get("label") or j["id"] for j in state.get("syncs", [])
            if j.get("mode", "oneway") == "oneway" and j["source"] == location]


def reset_bisync_baselines(state: dict, location: str, errors: list[str] | None = None) -> int:
    """Two-way jobs touching a re-established location rebuild their baseline (--resync never deletes)
    instead of treating every file missing from it as deleted. What couldn't be reset goes into errors."""
    n = 0
    for j in state.get("syncs", []):
        if j.get("mode") != "bisync":
            continue
        for d in sync_dests(j):
            if location in (j["source"], d):
                files = pair_baseline(j, d, False) + pair_baseline(j, d, True)
                folder = files[0].parent
                if not folder.exists() or os.access(folder, os.R_OK | os.W_OK | os.X_OK):
                    for f in files:
                        if f.exists():
                            f.unlink(missing_ok=True)
                            n += f.suffix == ".init"      # (the rest belongs to one)
                    continue
                # a root-cron sync's state lives in a root-owned folder: only root can see and remove it
                r = subprocess.run(["sudo", "-n", "sh", "-c",
                                    'n=0; for f; do if [ -e "$f" ]; then rm -f -- "$f" && case "$f" in *.init) n=$((n+1)) ;; esac; fi; done; '
                                    'echo "$n"', "sh", *map(str, files)], capture_output=True, text=True)
                if r.returncode == 0 and r.stdout.strip().isdecimal():
                    n += int(r.stdout.strip())
                elif errors is not None:
                    errors.append(f"{j.get('label') or j['id']}: couldn't reset its two-way baseline (needs sudo) "
                                  "— run it once with --resync before its next run, or it may carry deletions over")
    return n


MARKER_CHECK_BASH = r"""# --- .sync safety markers (generated by backupmanager) ---
# check_marker PATH: 0 = the marker recorded for this folder is there; 1 = no marker; 4 = couldn't check (the
# other machine / remote didn't answer — not the same as a missing marker); 2 = LOST (a
# recorded marker is gone: unplugged drive, dropped rclone mount, wrong folder); 3 = REPLACED (a
# different .sync than the one recorded, e.g. a fresh `touch .sync`). MARKER_INFO explains 2 and 3.
MARKER_PIN_DIR="@@PIN_DIR@@"
MARKER_PIN_ROOT=@@PIN_ROOT@@   # 1: root's own records (root reads and writes them itself)
MARKER_INFO=""
marker_field() { sed -n "s/^$1=//p" | head -n 1 | tr -d '\r[:space:]'; }
marker_pin_file() { printf '%s/%s' "$MARKER_PIN_DIR" "$(printf '%s' "$1" | sha256sum | cut -c1-16)"; }
check_marker() {
    local P="$1" PINF PIN="" TEXT="" MID MF PRESENT=0 ERR="" RC
    [[ "$P" == *:/ ]] || P="${P%/}"
    PINF=$(marker_pin_file "$P")
    PIN=$(bm_pin_read "$PINF" | marker_field id)
    MARKER_INFO=""
    if [[ "$P" =~ ^[^/:@]+@[^/:]+:/ ]]; then
        # rsync over SSH: user@host:/path
        MF="$P/.sync"
        TEXT=$(ssh -o BatchMode=yes -o ConnectTimeout=15 "${P%%:*}" "cat -- $(printf '%q' "${P#*:}/.sync")" 2>/dev/null); RC=$?
        if [[ $RC -eq 0 ]]; then PRESENT=1
        elif [[ $RC -eq 255 ]]; then MARKER_INFO="couldn't check its .sync marker (${P%%:*} didn't answer over SSH)"; return 4; fi
    elif [[ "$P" =~ ^[^/:]+: ]]; then
        if [[ "$P" == *: || "$P" == *:/ ]]; then MF="$P.sync"; else MF="$P/.sync"; fi
        ERR=$(mktemp 2>/dev/null || echo /dev/null)
        # (one small file: a cloud that doesn't answer is told in two minutes. With rclone's own limits it was half an hour, at each look)
        if TEXT=$(RCLONE_RETRIES=1 RCLONE_LOW_LEVEL_RETRIES=2 RCLONE_CONTIMEOUT=20s RCLONE_TIMEOUT="${BM_SMALL_WAIT:-60s}" rclone cat "$MF" 2>"$ERR"); then PRESENT=1
        elif [[ "$ERR" != /dev/null ]] && ! grep -qiE "object not found|directory not found|file not found|doesn't exist|does not exist|no such file" "$ERR"; then
            MARKER_INFO="couldn't check its .sync marker ($(tail -n 1 "$ERR" | cut -c1-160))"
            rm -f "$ERR"; declare -F give_back >/dev/null && give_back "$RCLONE_CONFIG"; return 4
        fi
        [[ "$ERR" != /dev/null ]] && rm -f "$ERR"
        declare -F give_back >/dev/null && give_back "$RCLONE_CONFIG"
    else
        MF="$P/.sync"
        if [[ -f "$MF" ]]; then PRESENT=1; TEXT=$(head -c 4096 "$MF" 2>/dev/null); fi
    fi
    MID=$(marker_field id <<< "$TEXT")
    if [[ $PRESENT -eq 0 ]]; then
        if [[ -n "$PIN" ]]; then
            MARKER_INFO="the .sync marker recorded for it ($(bm_pin_read "$PINF" | marker_field created)) is gone - drive unplugged, mount dropped or folder replaced?"
            return 2
        fi
        MARKER_INFO="no .sync marker"
        return 1
    fi
    if [[ -n "$PIN" ]]; then
        [[ "$MID" == "$PIN" ]] && return 0
        MARKER_INFO="its .sync (${MID:-plain, no id}) isn't the one recorded for it ($PIN) - a new or different folder?"
        return 3
    fi
    [[ "${MARKER_CAN_PIN:-0}" == 1 ]] && pin_marker "$P" "$MF" "$MID" "$TEXT"
    return 0
}
# First sighting of a marker that isn't recorded yet: record it (an empty .sync from an older version
# gets an id first, so a later `touch .sync` in an empty folder can be told apart from it).
# Write stdin to a file in a folder the user owns. Running as root, the write is done as that user (OWNER =
# uid:gid), so a symlink the user put there can never aim root's write at another file.
bm_owner_write() {   # BM_AS=uid:gid writes as that account instead (a folder another service owns)
    local AS="${BM_AS:-${OWNER:-}}"
    if [[ $EUID -eq 0 ]]; then
        [[ -n "$AS" ]] && command -v setpriv >/dev/null 2>&1 || return 1
        setpriv --reuid="${AS%%:*}" --regid="${AS##*:}" --clear-groups -- sh -c 'cat > "$1"' sh "$1"
    else
        cat > "$1"
    fi
}
bm_owner_read() {   # a file in your folder, read as you (as root: a link there can't show root's files)
    if [[ $EUID -eq 0 ]]; then
        [[ -n "${OWNER:-}" ]] && command -v setpriv >/dev/null 2>&1 || return 1
        setpriv --reuid="${OWNER%%:*}" --regid="${OWNER##*:}" --clear-groups -- cat -- "$1" 2>/dev/null
    else
        cat -- "$1" 2>/dev/null
    fi
}
bm_pin_read() { if [[ "$MARKER_PIN_ROOT" == 1 ]]; then cat -- "$1" 2>/dev/null; else bm_owner_read "$1"; fi; }
bm_owner_mkdir() {
    if [[ $EUID -eq 0 ]]; then
        [[ -n "${OWNER:-}" ]] && command -v setpriv >/dev/null 2>&1 || return 1
        setpriv --reuid="${OWNER%%:*}" --regid="${OWNER##*:}" --clear-groups -- mkdir -p -- "$1"
    else
        mkdir -p -- "$1"
    fi
}
pin_marker() {
    local P="$1" MF="$2" MID="$3" TEXT="$4" PINF NOW CREATED D
    PINF=$(marker_pin_file "$P")
    NOW=$(date -Iseconds)
    CREATED=$(marker_field created <<< "$TEXT")
    if [[ -z "$MID" ]]; then
        MID=$(od -An -N8 -tx1 /dev/urandom | tr -d ' \n')
        CREATED="$NOW"
        TEXT="# backupmanager .sync safety marker: syncs and backups only run while this file is here.
# Don't copy it into other folders. If it's lost, use 'Lost .sync Markers…' in backupmanager.
id=$MID
created=$NOW
generation=1
host=$(uname -n)
location=$P"
        if [[ "$P" =~ ^[^/:@]+@[^/:]+:/ ]]; then
            printf '%s\n' "$TEXT" | ssh -o BatchMode=yes -o ConnectTimeout=15 "${P%%:*}" \
                "cat > $(printf '%q' "${P#*:}/.sync")" 2>/dev/null || return 0
        elif [[ "$P" =~ ^[^/:]+: ]]; then
            printf '%s\n' "$TEXT" | rclone rcat "$MF" 2>/dev/null || return 0
            declare -F give_back >/dev/null && give_back "$RCLONE_CONFIG"
        else
            D="${MF%/*}"
            local DOWN
            DOWN=$(stat -L -c %u "$D" 2>/dev/null)
            # that account's own group — never the folder's (a folder chowned to a user often keeps group root)
            [[ -n "$DOWN" && "$DOWN" != 0 ]] && DOWN="$DOWN:$(id -g -- "$DOWN" 2>/dev/null || echo "${OWNER##*:}")"
            if [[ $EUID -ne 0 ]]; then
                { printf '%s\n' "$TEXT" > "$MF"; } 2>/dev/null || return 0
            elif [[ "$DOWN" == 0 ]]; then
                if [[ -n "$(find -L "$D" -maxdepth 0 -perm /022 2>/dev/null)" ]]; then
                    # root's folder, but others may write in it: they could have put a link where root writes
                    declare -F log_msg >/dev/null && log_msg "Couldn't record the .sync marker in $D (others can write there) - give it one by hand: backupmanager › .sync Markers."
                    return 0
                fi
                [[ -L "$MF" ]] && return 0
                { printf '%s\n' "$TEXT" > "$MF"; } 2>/dev/null || return 0
            else
                # a folder a user or service owns (yours, www-data's, postgres'…): written as that account
                if ! printf '%s\n' "$TEXT" | BM_AS="$DOWN" bm_owner_write "$MF" 2>/dev/null; then
                    declare -F log_msg >/dev/null && log_msg "Couldn't record the .sync marker in $D."
                    return 0
                fi
            fi
            # (on its disk before it's recorded: after a power cut the record was there and the marker empty - "replaced", for ever)
            if declare -F bm_flush_one >/dev/null && ! bm_flush_one "$D"; then return 0; fi
        fi
    fi
    local REC
    REC=$(printf 'id=%s\ncreated=%s\ngeneration=1\nhost=%s\nlocation=%s\npinned=%s\n' \
        "$MID" "${CREATED:-$NOW}" "$(uname -n)" "$P" "$NOW")
    if [[ "$MARKER_PIN_ROOT" == 1 ]]; then   # root's own folder: root writes it (a temporary name first)
        mkdir -p -m 755 "$MARKER_PIN_DIR" 2>/dev/null && printf '%s\n' "$REC" > "$PINF.tmp.$$" && chmod 644 "$PINF.tmp.$$" &&
            mv -f "$PINF.tmp.$$" "$PINF"
        return 0
    fi
    bm_owner_mkdir "$MARKER_PIN_DIR" 2>/dev/null || return 0
    printf '%s\n' "$REC" | bm_owner_write "$PINF" 2>/dev/null
    return 0
}
"""


# --- 🧭 Breadcrumbs: who a folder / backup drive is, so a missing or moved one is noticed and found again ---
CRUMB_NAME = ".backupmanager-crumb.json"
CRUMB_STATE_DIR = CONFIG_DIR / "hooks" / "crumbs"   # (= HOOKS_DIR / "crumbs") <id>.seen = this crumb has been written, so it must be there


def _is_local(loc: str) -> bool:
    return bool(loc) and loc.startswith(("/", "~"))


def crumb_read(folder: str) -> dict | None:
    try:
        text = (Path(os.path.expanduser(folder)) / CRUMB_NAME).read_text(encoding="utf-8", errors="replace")
    except OSError:
        return None
    try:
        d = json.loads(text)
        return d if isinstance(d, dict) and d.get("id") else None
    except ValueError:      # (scripts of before 2026-12-16 wrote a " or \\ in the path as it is: its id is still good)
        m = re.search(r'^\s*"id": "([^"]+)"', text, re.M)
        return {"id": m.group(1)} if m else None


def fs_identity(path: str) -> dict:
    """Which disk / pool / subvolume a folder is on — these survive renames and remounts."""
    out: dict = {}
    rc, line = _run_quiet(["findmnt", "-rn", "-o", "SOURCE,TARGET,FSTYPE,UUID,LABEL", "-T", path], timeout=10)
    line = (line.strip().splitlines() or [""])[-1]      # (the top one; -r: a space in a name is written \\x20)
    f = [shown_path(decode_findmnt(x)) for x in line.split(" ")] if rc == 0 else []
    if len(f) >= 3:
        out.update({"device": f[0], "mount_point": f[1], "fstype": f[2]})
        if len(f) >= 4 and f[3] not in ("", "-"):
            out["fs_uuid"] = f[3]
        if len(f) >= 5:
            out["label"] = " ".join(f[4:])
        if out["fstype"] == "zfs":
            rc2, g = _run_quiet(["zfs", "get", "-H", "-o", "value", "guid", f[0]], timeout=10)
            out["zfs_dataset"] = f[0]
            if rc2 == 0 and g.strip():
                out["zfs_guid"] = g.strip()
        elif out["fstype"] == "btrfs":
            rc2, sv = _run_quiet(["btrfs", "subvolume", "show", path], timeout=10)
            m = re.search(r"^\s*UUID:\s*(\S+)", sv, re.M) if rc2 == 0 else None
            if m:
                out["btrfs_subvol_uuid"] = m.group(1)
        if f[0].startswith("/dev/"):
            rc3, ser = _run_quiet(["lsblk", "-ndo", "SERIAL,TRAN", f[0]], timeout=10)
            parts = ser.split() if rc3 == 0 else []
            if parts:
                out["serial"] = parts[0]
            if len(parts) > 1:
                out["bus"] = parts[1]
    return out


def crumb_write(folder: str, cid: str, role: str, jobs: list[str]) -> bool:
    """Write / refresh the crumb (never overwrites another folder's id). True when it's there afterwards."""
    p = Path(os.path.expanduser(folder))
    if not p.is_dir():
        return False
    old = crumb_read(str(p)) or {}
    if old and old.get("id") != cid:
        return False
    data = {"backupmanager_crumb": 1, "id": cid, "role": role, "path": str(p), "host": socket.gethostname(),
            "jobs": sorted(set(old.get("jobs", [])) | set(jobs)), "fs": fs_identity(str(p)),
            "created": old.get("created") or time.strftime("%Y-%m-%dT%H:%M:%S"),
            "updated": time.strftime("%Y-%m-%dT%H:%M:%S"),
            "about": "backupmanager breadcrumb: identifies this folder for its backup jobs, so a missing or "
                     "moved one is noticed and found again. Keep it: without it the jobs stop until 🩺 Setup Doctor › 🧭 puts it back."}
    tmp = p / (CRUMB_NAME + ".tmp")
    try:
        try:
            write_flushed(tmp, json.dumps(data, indent=2) + "\n")
            os.replace(tmp, p / CRUMB_NAME)
            flush_folder(p)      # (first this, then the note that it's there: after a power cut the note was there and it wasn't)
        except OSError:     # (a full disk: no half note left in your folder)
            with contextlib.suppress(OSError):
                tmp.unlink(missing_ok=True)
            raise
        CRUMB_STATE_DIR.mkdir(parents=True, exist_ok=True)
        seen, disk = CRUMB_STATE_DIR / f"{cid}.seen", crumb_disk(str(p))
        if not seen.exists() or (disk and seen.read_text(errors="replace").strip() != disk):
            seen.write_text(disk + "\n" if disk else "")
        return True
    except OSError:
        return False


def crumb_disk(folder: str) -> str:
    """Which file system a folder is on, as the scripts write it down beside "a breadcrumb is there" ("" = can't be told)."""
    rc, out = _run_quiet(["bash", "-c", CRUMB_DISK_BASH + 'bm_disk_of "$1"', "disk", folder], timeout=15)
    return out.strip() if rc == 0 else ""


def crumb_cut_off(folder: str, cid: str) -> bool:
    """The breadcrumb that was here is empty or gone, and this is still the same place for certain (a power cut took it): the
    scripts' own check (bm_crumb_cut). For a folder that can't be told, False."""
    rc, _o = _run_quiet(["bash", "-c", crumb_fn_bash("") + 'bm_crumb_cut "$1" "$2"', "cut", folder, cid], timeout=30)
    return rc == 0


def folder_holds(path: str) -> str:
    """In a few words: which disk a folder is on, and what's in it."""
    mp, src = local_mount_info(path)
    try:
        names = sorted(os.listdir(path))
    except OSError as e:
        return f"it can't be looked into ({e.strerror or e})"
    return f"on {src or 'a disk'} (mounted at {mp}), " + ("empty" if not names else ", ".join(names[:5]) + (" …" if len(names) > 5 else ""))


def crumb_places(kind: str, job: dict) -> list[tuple[str, str]]:
    """(role, local path) for a job: its source folders and its local destinations."""
    out = []
    if kind == "sync":
        out += [("source", job.get("source", ""))] + [("destination", d) for d in sync_dests(job)]
    else:
        out += [("source", s) for s in job_sources(job)]
        if kind != "kopia":   # kopia keeps its own files at the repository root — no extra file there
            out += [("destination", r["repo"]) for r in restic_repos(job)]
    return [(r, os.path.expanduser(p)) for r, p in out if _is_local(p)]


def ensure_job_crumbs(kind: str, job: dict) -> dict:
    """Give every local source / destination of a job an id and write its crumb where possible.
    Returns {path: id}. Remote places get none (the provider can read whatever is put there)."""
    known = {c.get("path"): c.get("id") for c in job.get("crumbs") or [] if c.get("path")}
    name = f"{kind}:{job.get('name') or job.get('label') or job.get('id')}"
    out, keep = {}, []
    for role, path in crumb_places(kind, job):
        on_disk = crumb_read(path)
        # the crumb on the disk, else the id this job already has (an unplugged drive keeps it), else — a
        # destination not made yet — one from its path, the same in every job that shares it
        # — and the id this job's note HAS been written with stays: another drive plugged in there at the moment its files are
        # written again isn't taken for the right one (🧭 in the Setup Doctor takes a new drive on purpose: crumb_accept)
        had = known.get(path) if known.get(path) and (CRUMB_STATE_DIR / f"{known[path]}.seen").exists() else ""
        cid = had or (on_disk or {}).get("id") or known.get(path) or \
            (uuid.uuid5(uuid.NAMESPACE_URL, "bm-crumb:" + os.path.realpath(path)).hex if role == "destination"
             else uuid.uuid4().hex)
        try:
            # (a destination that had one, and hasn't now: an unplugged drive leaves its bare folder behind, and a breadcrumb put there let
            # the next backups go onto this computer's own disk. The Doctor's 🧭 takes it when it's meant so)
            if role == "destination" and not on_disk and (CRUMB_STATE_DIR / f"{cid}.seen").exists():
                fits = crumb_cut_off(path, cid)
            else:
                fits = role == "destination" or any(os.scandir(path))
            if os.path.isdir(path) and fits:
                crumb_write(path, cid, role, [name])
        except OSError:
            pass
        out[path] = cid
        keep.append({"role": role, "path": path, "id": cid})
    job["crumbs"] = keep
    return out


def crumb_accept(state: dict, path: str) -> list[tuple[str, dict, list]]:
    """A new drive or folder at `path`, on purpose: every job that uses it takes the id that's there now. Returns the jobs
    changed, each with its notes as they were (its files must be written again; when that fails, they're put back)."""
    cid = (crumb_read(path) or {}).get("id")
    out = []
    for kind, job in all_jobs(state) if cid else []:
        mine = [c for c in job.get("crumbs") or [] if c.get("path") == path and c.get("id") != cid] \
            if kind in ("restic", "borg", "kopia", "tar", "sync") else []
        if mine:
            out.append((kind, job, copy.deepcopy(job["crumbs"])))
        for c in mine:
            c["id"] = cid
    return out


def crumb_fn_bash(job: str) -> str:
    return CRUMB_BASH.replace("@@STATE@@", _bash_dq(str(CRUMB_STATE_DIR))).replace("@@JOB@@", _bash_dq(job)).replace(
        "@@MADE@@", _bash_dq(str(backup_logs_dir("tar"))))


def crumb_dst_paths(kind: str, job: dict) -> list[str]:
    """Each destination's folder whose breadcrumb is checked ('' = not one on this computer), in the order of restic_repos."""
    return [os.path.expanduser(r["repo"]) if _is_local(r["repo"]) and kind != "kopia" else "" for r in restic_repos(job)]


def crumb_bash(kind: str, job: dict, sources_var: str = "SOURCE_DIRS", dsts_read: bool = False) -> str:
    """Bash: crumb_guard / crumb_write and the ids of this job's sources (CRUMB_SRC_IDS) and destinations.
    dsts_read: the script reads CRUMB_DST_PATHS from a helper file (Borg's .crumbdests) — not written in here."""
    ids = ensure_job_crumbs(kind, job)
    srcs = [os.path.expanduser(s) for s in job_sources(job)]
    dsts = crumb_dst_paths(kind, job)
    q = shlex.quote
    return (DEST_THERE_BASH + crumb_fn_bash(f"{kind}:{job.get('name')}") +
            "CRUMB_SRC_IDS=(" + " ".join(q(ids.get(s, "")) for s in srcs) + ")\n" +
            ("" if dsts_read else "CRUMB_DST_PATHS=(" + " ".join(q(d) for d in dsts) + ")\n") +
            "CRUMB_DST_IDS=(" + " ".join(q(ids.get(d, "")) for d in dsts) + ")\n")


# Every engine and Backrest plans, after a backup: a drive that drops out while it runs leaves its bare mount folder behind,
# and a tool that makes its folders again writes the rest there, on this computer's own disk, and says it went fine.
DEST_THERE_BASH = r"""
bm_dest_note() {   # bm_dest_note ADDRESS [CRUMB_PATH CRUMB_ID] — before the backup: which disk the destination is on, and is its breadcrumb there?
    BM_AT="${1#local:}" BM_AT_DEV="" BM_AT_CRUMB="" BM_AT_ID="${3:-}"
    [[ "$BM_AT" == /* ]] && BM_AT_DEV=$(stat -Lc %d -- "$BM_AT/." 2>/dev/null)     # ("/.": a share mounted on first access is mounted by asking)
    [[ -n "${2:-}" && -n "${3:-}" && -s "$2/$CRUMB_NAME" ]] && BM_AT_CRUMB="$2"
    return 0
}
bm_dest_auto() {   # on an automount point (x-systemd.automount): unmounted when nobody used it for a while, mounted again at the next access,
    # often with another number. Nothing can have been written beside it: opening the folder mounts it, or fails
    local T F
    read -r T F < <(findmnt -rn -o TARGET,FSTYPE -T "$BM_AT/." 2>/dev/null | tail -n 1)
    [[ -n "$T" && "$F" != autofs ]] && findmnt -rn -t autofs -o TARGET 2>/dev/null | grep -qxF -- "$T"
}
bm_dest_there() {   # bm_dest_there [COMMAND…] — is it still that place? Asked before a backup counts, before old ones are removed and
    # before a breadcrumb is written. COMMAND reads the repository itself (a server's disk can drop out too). False: BM_GONE says why
    local W SAY="What was written may be in that folder on this computer's own disk (you don't see it while the drive is there)."
    BM_GONE=""
    if [[ -n "${BM_AT_DEV:-}" && "$(stat -Lc %d -- "$BM_AT/." 2>/dev/null)" != "$BM_AT_DEV" ]] && ! bm_dest_auto; then
        BM_GONE="the drive of $BM_AT went away while the backup ran. $SAY"
        return 1
    fi
    if [[ -n "${BM_AT_CRUMB:-}" ]] && ! crumb_guard destination "$BM_AT_CRUMB" "$BM_AT_ID"; then
        BM_GONE="it went away while the backup ran: $CRUMB_INFO. $SAY"
        return 1
    fi
    (( $# )) || return 0
    for W in 5 20 ""; do     # (a server that doesn't answer for a moment is asked again)
        "$@" >/dev/null 2>&1 && return 0
        [[ -n "$W" ]] && sleep "${BM_LOOK_WAIT:-$W}"
    done
    BM_GONE="the repository can't be opened any more right after the backup - did its drive or server go away while it ran?"
    return 1
}
"""


CRUMB_DISK_BASH = r"""
bm_disk_of() {   # FOLDER → which file system it's on, the same after a restart ("" = can't be told: a network share, some USB adapters)
    local U R F
    read -r F < <(findmnt -n -o FSTYPE -T "$1" 2>/dev/null | tail -n 1)
    read -r U < <(findmnt -n -o UUID -T "$1" 2>/dev/null | tail -n 1)
    if [[ "$F" == zfs ]]; then U=$(stat -f -c %i -- "$1" 2>/dev/null); R=/
    else read -r R < <(findmnt -n -o FSROOT -T "$1" 2>/dev/null | tail -n 1); fi      # (Btrfs: the subvolume too, they share one id)
    [[ -n "$U" && -n "$R" ]] && printf '%s\n' "$F $U $R"
    return 0
}
"""
CRUMB_BASH = CRUMB_DISK_BASH + r"""# --- breadcrumbs (generated by backupmanager): is this the right folder / drive? ---
CRUMB_NAME=".backupmanager-crumb.json"
CRUMB_MADE="@@MADE@@"     # (where tar jobs list the archives they made)
CRUMB_STATE="@@STATE@@"
CRUMB_INFO=""
crumb_write() {   # crumb_write ROLE PATH ID  (under another name first: on a full disk no empty note stays behind; *.tmp: syncs leave it out)
    local P="$2" J="@@JOB@@" T="$2/$CRUMB_NAME.$$.tmp"
    P=${P//\\/\\\\}; P=${P//\"/\\\"}; P=${P//$'\n'/\\n}; P=${P//$'\t'/\\t}
    J=${J//\\/\\\\}; J=${J//\"/\\\"}
    if ! { printf '{\n  "backupmanager_crumb": 1,\n  "id": "%s",\n  "role": "%s",\n  "path": "%s",\n  "host": "%s",\n  "jobs": ["%s"],\n  "created": "%s"\n}\n' \
        "$3" "$1" "$P" "$(uname -n)" "$J" "$(date +%Y-%m-%dT%H:%M:%S)" > "$T" && [[ -s "$T" ]] && bm_crumb_place "$T" "$2/$CRUMB_NAME"; } 2>/dev/null; then
        rm -f -- "$T" 2>/dev/null
        return 1
    fi
    bm_crumb_seen "$2" "$3"
}
# (on the drive first, then the note that it's there: a power cut left the note without the breadcrumb, and the job never ran again)
bm_crumb_place() { if declare -F bm_place >/dev/null; then bm_place "$1" "$2"; else mv -f -- "$1" "$2"; fi; }
bm_crumb_seen() {   # PATH ID: "this breadcrumb is there", and on which file system
    local D F="$CRUMB_STATE/$2.seen"; D=$(bm_disk_of "$1")
    [[ -e "$F" ]] && [[ -z "$D" || "$(head -n 1 -- "$F" 2>/dev/null)" == "$D" ]] && return 0
    mkdir -p "$CRUMB_STATE" && { [[ -n "$D" ]] && printf '%s\n' "$D"; :; } > "$F"
}
bm_crumb_blank() { [[ -r "$1" && -z "$(tr -d '\0' < "$1" 2>/dev/null | head -c 1)" ]]; }     # (nothing in it, or only zeros: a full disk or a power cut)
bm_crumb_cut() {   # PATH ID → true: its breadcrumb is empty or gone, and this is the same place for certain: the file system it was written on, and
    # either the empty breadcrumb itself or this job's kind of backups in it. Anything less may be another drive, or the bare folder of one that's away
    local P="${1%/}" WAS L N
    WAS=$(head -n 1 -- "$CRUMB_STATE/$2.seen" 2>/dev/null)
    [[ -n "$WAS" && -d "$P" && "$(bm_disk_of "$P")" == "$WAS" ]] || return 1
    if [[ -e "$P/$CRUMB_NAME" ]]; then [[ -f "$P/$CRUMB_NAME" ]] && bm_crumb_blank "$P/$CRUMB_NAME"; return; fi
    [[ -s "$P/config" && -d "$P/data" ]] && return 0      # (restic, Borg)
    for L in "$CRUMB_MADE"/.*.made."$(printf '%s' "$P" | md5sum | cut -c1-12)" "$CRUMB_MADE"/.*.made."$(printf '%s' "$P/" | md5sum | cut -c1-12)"; do
        N=$(tail -n 1 -- "$L" 2>/dev/null); [[ -n "$N" && -s "$P/$N" ]] && return 0      # (tar: the newest one made there)
    done
    return 1
}
crumb_guard() {   # crumb_guard ROLE PATH ID → 0 = fine; 1 = wrong / missing (CRUMB_INFO says why)
    local ROLE="$1" P="${2%/}" ID="$3"
    CRUMB_INFO=""
    [[ -n "$ID" && -n "$P" ]] || return 0
    if [[ -s "$P/$CRUMB_NAME" ]] && ! bm_crumb_blank "$P/$CRUMB_NAME"; then   # (an empty one says nothing: a full disk left it)
        grep -q "\"id\": *\"$ID\"" "$P/$CRUMB_NAME" && { bm_crumb_seen "$P" "$ID"; return 0; }
        CRUMB_INFO="a different folder or drive is at $P (its breadcrumb belongs to something else) - wrong drive plugged in? (A new one on purpose: Setup Doctor › 🧭)"
        return 1
    fi
    if [[ -e "$CRUMB_STATE/$ID.seen" ]] && bm_crumb_cut "$P" "$ID"; then
        crumb_write "$ROLE" "$P" "$ID"
        declare -F log_line >/dev/null && log_line "NOTE: the breadcrumb at $P was empty or gone (a power cut?) - it's the same disk and folder, so it was written again"
        return 0
    fi
    if [[ -e "$CRUMB_STATE/$ID.seen" ]]; then
        CRUMB_INFO="the breadcrumb at $P is gone - drive not plugged in / not mounted, or the folder was replaced or moved (Setup Doctor › 🧭 finds it, or takes this one if it's right)"
        return 1
    fi
    if [[ "$ROLE" == source ]]; then
        if [[ -d "$P" && -n "$(ls -A "$P" 2>/dev/null)" ]]; then crumb_write source "$P" "$ID"; return 0; fi
        CRUMB_INFO="$P is missing or empty - drive not mounted?"
        return 1
    fi
    return 0
}
"""


def crumbs_forget(kind: str, job: dict) -> None:
    """A removed job's destinations: "there must be a breadcrumb here" is forgotten for places no other job uses — a new
    job for the same folder (its old repository deleted) was refused at every run."""
    try:
        st = json.loads(STATE_FILE.read_text())
    except (OSError, ValueError):
        return
    used = {c.get("id") for k in ("restic_jobs", "backup_jobs", "syncs", "backrest_jobs") for j in st.get(k) or []
            if isinstance(j, dict) and not (j.get("name") == job.get("name") and j.get("engine", "restic") == job.get("engine", "restic")
                                            and k in ("restic_jobs", "backup_jobs"))
            for c in j.get("crumbs") or [] if isinstance(c, dict)}
    for c in job.get("crumbs") or []:
        if c.get("role") == "destination" and c.get("id") and c["id"] not in used:
            with contextlib.suppress(OSError):
                (CRUMB_STATE_DIR / f"{c['id']}.seen").unlink(missing_ok=True)


def _mount_path(field: str) -> str:
    """A folder as /proc/mounts writes it (a space is \\040; letters like ü are written as they are)."""
    return re.sub(r"\\([0-7]{3})", lambda m: chr(int(m[1], 8)), field)


def crumb_scan_roots() -> list[str]:
    """Mounted filesystems worth looking through (real disks, pools, USB drives — not /proc, /sys, snaps)."""
    keep = {"ext2", "ext3", "ext4", "xfs", "btrfs", "zfs", "vfat", "exfat", "ntfs", "ntfs3", "fuseblk", "f2fs",
            "jfs", "reiserfs", "hfsplus", "apfs", "nfs", "nfs4", "cifs", "smb3", "fuse.sshfs", "fuse.mergerfs"}
    out = []
    try:
        for line in Path("/proc/mounts").read_text(errors="surrogateescape").splitlines():
            f = line.split()
            if len(f) > 2 and f[2] in keep:
                mp = fstab_unescape(f[1])
                if not mp.startswith(("/proc", "/sys", "/dev", "/snap", "/boot", "/var/lib/docker", "/run/user")):
                    out.append(mp)
    except OSError:
        pass
    home = str(HOME)
    if home not in out:
        out.append(home)
    return sorted(set(out), key=len)


def _snapshot_mounts() -> set[str]:
    """Where ZFS snapshots are mounted (their source is named pool/dataset@snapshot)."""
    out = set()
    with contextlib.suppress(OSError):
        for line in Path("/proc/mounts").read_text(errors="surrogateescape").splitlines():
            f = line.split()
            if len(f) > 2 and f[2] == "zfs" and "@" in f[0]:
                out.add(_mount_path(f[1]))
    return out


def _btrfs_readonly_subvol(path: str) -> bool:
    """Is this folder the top of a read-only Btrfs subvolume (what snapshot tools make)?"""
    try:
        if os.stat(path).st_ino != 256:      # (every subvolume's top folder has this number)
            return False
        fd = os.open(path, os.O_RDONLY | os.O_DIRECTORY)
        try:
            flags = fcntl.ioctl(fd, 0x80089419, b"\0" * 8)      # BTRFS_IOC_SUBVOL_GETFLAGS
        finally:
            os.close(fd)
        return bool(int.from_bytes(flags, sys.byteorder) & 2)      # BTRFS_SUBVOL_RDONLY
    except OSError:
        return False


def in_snapshot(path: str, mounts: set[str] | None = None) -> bool:
    """Is this folder inside a snapshot — a frozen copy, never the place a job should use?"""
    mounts = _snapshot_mounts() if mounts is None else mounts
    p = Path(path)
    if {".snapshots", ".zfs"} & set(p.parts):
        return True
    for d in (p, *p.parents):
        if d == d.parent:      # (the system's own top folder may be read-only: that says nothing about your folders)
            return False
        if str(d) in mounts or _btrfs_readonly_subvol(str(d)):
            return True
        if os.path.ismount(d):
            return False
    return False


def crumb_scan(roots: list[str] | None = None, depth: int = 6, budget: float = 90.0) -> dict[str, list[dict]]:
    """{crumb id: [{'path', 'crumb'}]} for every crumb found (each folder tree walked once; not in snapshots: a
    frozen copy has the same crumb, and a job moved there would back up the same old files for ever)."""
    snaps = _snapshot_mounts()
    found: dict[str, list[dict]] = {}
    seen_dirs: set[str] = set()
    deadline = time.time() + budget
    roots = roots or crumb_scan_roots()
    own = {r.rstrip("/") or "/" for r in roots}     # (each looked through by itself, to its full depth: not cut short from above)
    for root in roots:
        if in_snapshot(root, snaps):
            continue
        base = root.rstrip("/").count("/")
        for dirpath, dirs, files in os.walk(root, onerror=lambda e: None):
            if time.time() > deadline:
                return found
            if dirpath in seen_dirs:
                dirs[:] = []
                continue
            seen_dirs.add(dirpath)
            if CRUMB_NAME in files:
                c = crumb_read(dirpath)
                if c and not in_snapshot(dirpath, snaps):
                    found.setdefault(c["id"], []).append({"path": dirpath, "crumb": c})
            inside_repo = ("config" in files and "data" in dirs and ("keys" in dirs or "README" in files))
            if inside_repo or dirpath.rstrip("/").count("/") - base >= depth:
                dirs[:] = []        # a restic / borg repository's insides, or deep enough
            else:
                dirs[:] = [d for d in dirs if d not in (".cache", "node_modules", ".git", ".Trash-1000", ".snapshots", ".zfs")
                           and os.path.join(dirpath, d) not in snaps and os.path.join(dirpath, d) not in own]
    return found


CRUMB_OTHER = "a different folder / drive is there"


def crumb_problems(state: dict) -> list[dict]:
    """Every job place whose crumb is missing or different (cheap: only looks at the recorded paths)."""
    out = []
    for kind, job in all_jobs(state):
        if kind not in ("restic", "borg", "kopia", "tar", "sync"):
            continue
        for c in job.get("crumbs") or []:
            if not (CRUMB_STATE_DIR / f"{c['id']}.seen").exists():
                continue            # never written yet: nothing to miss
            here = crumb_read(c["path"])
            if here and here.get("id") == c["id"]:
                continue
            out.append({"kind": kind, "job": job, "role": c["role"], "path": c["path"], "id": c["id"],
                        "why": CRUMB_OTHER if here else
                        ("it's gone" if not os.path.exists(c["path"]) else "its breadcrumb is gone")})
    return out


def marker_check_bash(pin_dir: Path | None = None) -> str:
    """pin_dir: root's own folder for a job root runs (its records are read and written there, as root) — else your
    MARKER_PIN_DIR (as you)."""
    return MARKER_CHECK_BASH.replace("@@PIN_DIR@@", _bash_dq(str(pin_dir or MARKER_PIN_DIR))).replace(
        "@@PIN_ROOT@@", "1" if pin_dir else "0")


# --- MARKERS & SYNC-LOOP GUARD ---
def sync_marker_present(location: str) -> bool | None:
    """True when the recorded marker is there, False when missing/lost/replaced, None if unreachable."""
    st = marker_status(location)["state"]
    return None if st == "unknown" else st == "ok"


def _norm_rel(p: str) -> str:
    return "/".join(x for x in p.strip().split("/") if x and x != ".")


def resolve_sync_endpoint(location: str, mounts: list[dict]) -> tuple[str, str, dict | None]:
    """(namespace, path, mount): a local folder inside an rclone mount *is* that remote path."""
    if is_rclone_remote(location):
        name, sub = split_remote_spec(location)
        return name, _norm_rel(sub), None
    p = os.path.normpath(os.path.abspath(os.path.expanduser(location)))
    best = None
    for m in mounts:
        mp = os.path.normpath(os.path.abspath(os.path.expanduser(m.get("mount_point", ""))))
        if mp and (p == mp or p.startswith(mp.rstrip("/") + "/")):
            if best is None or len(mp) > len(best[0]):
                best = (mp, m)
    if best:
        mp, m = best
        name, sub = split_remote_spec(m.get("remote", ""))
        rel = p[len(mp):].strip("/")
        return name, _norm_rel("/".join(x for x in (sub, rel) if x)), m
    return "local", p, None


def _paths_overlap(a: str, b: str) -> bool:
    if a == b or not a or not b:
        return True
    a2, b2 = a.rstrip("/") + "/", b.rstrip("/") + "/"
    return a2.startswith(b2) or b2.startswith(a2)


def sync_loop_problem(source: str, dests: list[str], mounts: list[dict]) -> str | None:
    """Block syncs whose two sides are really the same place (e.g. a mount of the very remote path)."""
    src = resolve_sync_endpoint(source, mounts)
    for d in dests:
        dst = resolve_sync_endpoint(d, mounts)
        if src[0] != dst[0] or not _paths_overlap(src[1], dst[1]):
            continue
        via = [(loc, r) for loc, r in ((source, src), (d, dst)) if r[2]]
        if not via:
            return (f"Path 1 ({source}) and Path 2 ({d}) are the same folder or one is inside the other. "
                    "Syncing them would copy the folder into itself.")
        loc, r = via[0]
        unit = r[2].get("unit_name") or f"rclone-mount-{r[2].get('name')}.service"
        other = d if loc == source else source
        return (f"Sync loop blocked: {loc} is inside the rclone mount {unit}, so it really is "
                f"{r[0]}{r[1]}, which overlaps {other}. rclone would be syncing the remote onto itself "
                "through the mount. Pick a folder outside the mount, or sync remote-to-remote instead.")
    return None




def shared_mirror_dest(res: dict, syncs: list[dict], mounts: list[dict], editing: dict | None = None) -> list[str]:
    """Other one-way syncs whose Path 2 meets this one's where a mirror deletes: a mirror removes everything in its
    Path 2 that isn't in its own Path 1 — so also what another sync brought there (the same folder, or one inside it)."""
    out = []
    def wipes(a: dict, da: str, b: str) -> bool:     # a's mirror into da reaches b
        x, y = resolve_sync_endpoint(da, mounts), resolve_sync_endpoint(b, mounts)
        return a.get("mode", "oneway") == "oneway" and x[0] == y[0] and \
            (x[1] == y[1] or not x[1] or (y[1].rstrip("/") + "/").startswith(x[1].rstrip("/") + "/"))
    for j in syncs:
        if j is editing or (j.get("mode") == "bisync" and res.get("mode") == "bisync"):
            continue
        # (a two-way sync brings files to BOTH its sides: a mirror into one of them deletes them, and the two-way sync then
        # deletes them on its other side as well)
        both = lambda x: sync_dests(x) + ([x["source"]] if x.get("mode") == "bisync" else [])  # noqa: E731
        for d in both(res):
            for jd in both(j):
                if wipes(res, d, jd):
                    out.append(f"this sync's mirror into {d} would delete what '{j.get('label') or j.get('id')}' puts in {jd}")
                if wipes(j, jd, d):
                    out.append(f"'{j.get('label') or j.get('id')}' mirrors into {jd} and would delete what this sync puts in {d}")
    return out


def opposing_sync_problem(res: dict, syncs: list[dict], mounts: list[dict], editing: dict | None = None) -> str | None:
    """Two syncs pointing in opposite directions over the same folders (A→B and B→A, or a mirror next to a two-way
    sync of the same pair): each run deletes or overwrites what the other just brought over."""
    mode = res.get("mode", "oneway")
    ep = lambda loc: resolve_sync_endpoint(loc, mounts)  # noqa: E731
    def meets(a: str, b: str) -> bool:
        x, y = ep(a), ep(b)
        return x[0] == y[0] and _paths_overlap(x[1], y[1])
    for j in syncs:
        jmode = j.get("mode", "oneway")
        # two copies never delete anything; a copy against a mirror going the other way does lose files (the
        # mirror deletes what's new on its side before the copy brings it over)
        if j is editing or (jmode == "copy" and mode == "copy"):
            continue
        any_copy = "copy" in (jmode, mode)
        if any_copy and "bisync" in (jmode, mode):
            continue   # a copy next to a two-way sync: the two-way one just picks up what the copy brought (either way round)
        for d in sync_dests(res):
            for jd in sync_dests(j):
                forward = meets(res["source"], jd) and meets(d, j["source"])           # A→B and B→A
                same_pair = (jmode == "bisync" or mode == "bisync") and not any_copy
                same_pair = same_pair and meets(res["source"], j["source"]) and meets(d, jd)
                if forward or same_pair:
                    name = j.get("label") or j["id"]
                    return (f"Sync job '{name}' already syncs {j['source']} → {jd}. With this one going the other "
                            "way over the same folders, each run would delete or overwrite what the other one just "
                            "copied, and files get lost. Use one two-way sync instead, or Copy mode (never deletes).")
    return None
