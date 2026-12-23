# --- 🗂 CHANGED FILES: originals & earlier versions of every file backupmanager changes ---
# Before backupmanager changes a file it keeps:
#   • the ORIGINAL — the file as it was before backupmanager ever touched it — next to it as <name>.old-<time>
#     (only for files that existed before backupmanager; kept forever by default), and
#   • a COPY of each earlier version in a separate folder (the "copies" folder; kept 30 days by default).
# Both can be looked at, compared, put back and deleted on 🛟 Backups › 🗂 Changed Files. The copies folder is part
# of the config backup. Plain files only: `cp file.old-… file` puts an original back without this program.
FH_DIR_DEFAULT = CONFIG_DIR / "file-history"
FH_SETTINGS: dict = {}            # the app's state["file_history"] (set at start-up); defaults below
class _FhLock:
    """One change of the index at a time: between this window's threads, and between two windows (each read the index,
    added its own copies and wrote it back: the other's were no longer listed)."""

    def __init__(self) -> None:
        self._lock, self._depth, self._fh = threading.RLock(), 0, None

    def __enter__(self):
        self._lock.acquire()
        self._depth += 1
        if self._depth == 1:
            try:
                CONFIG_DIR.mkdir(mode=0o700, parents=True, exist_ok=True)
                self._fh = open(CONFIG_DIR / ".file-history.lock", "a")
                for _ in range(50):     # (5 seconds at most: history never blocks a save)
                    try:
                        fcntl.flock(self._fh, fcntl.LOCK_EX | fcntl.LOCK_NB)
                        break
                    except OSError:
                        time.sleep(0.1)
            except OSError:
                self._fh = None
        return self

    def __exit__(self, *exc) -> None:
        self._depth -= 1
        if self._depth == 0 and self._fh:
            self._fh.close()
            self._fh = None
        self._lock.release()


FH_LOCK = _FhLock()
FH_ORIG_MODES = {"forever": "Keep forever (recommended)", "days": "Keep for a number of days",
                 "none": "Don't keep it next to the file"}
FH_COPY_MODES = {"days": "Keep for a number of days (default 30)", "forever": "Keep forever",
                 "none": "Don't keep copies (at your own risk)"}
FH_PSEUDO = {"crontab:user": "your crontab (crontab -l)", "crontab:root": "root's crontab (sudo crontab -l)"}
FH_CLEAN_TIMER = "backupmanager-file-history-cleanup"
FH_TOGETHER_SECS = 120            # versions this close together count as one change


def fh_settings(state: dict | None = None) -> dict:
    s = (state.get("file_history") if state is not None else FH_SETTINGS) or {}

    def days(key: str, default: int) -> int:
        try:
            return max(1, min(36500, int(s.get(key, default))))
        except (TypeError, ValueError):
            return default
    orig = s.get("orig", "forever")
    copies = s.get("copies", "days")
    return {"orig": orig if orig in FH_ORIG_MODES else "forever", "orig_days": days("orig_days", 365),
            "copies": copies if copies in FH_COPY_MODES else "days", "copies_days": days("copies_days", 30),
            # (r2-app-b-3: a folder without a leading / — saved by an older version — was under whatever folder the app was started in: the
            # copies were spread over several places, and "put it back" looked in one of them. The usual folder instead)
            "dir": s.get("dir") if isinstance(s.get("dir"), str) and os.path.isabs(os.path.expanduser(s["dir"])) else str(FH_DIR_DEFAULT)}


def fh_dir(state: dict | None = None) -> Path:
    return Path(os.path.expanduser(fh_settings(state)["dir"]))


def fh_all_off(state: dict | None = None) -> bool:
    s = fh_settings(state)
    return s["orig"] == "none" and s["copies"] == "none"


def fh_settings_text(state: dict | None = None) -> str:
    s = fh_settings(state)
    o = {"forever": "kept forever", "days": f"kept {s['orig_days']} days",
         "none": "[bold red]not kept[/bold red]"}[s["orig"]]
    c = {"forever": "kept forever", "days": f"kept {s['copies_days']} days",
         "none": "[bold red]not kept[/bold red]"}[s["copies"]]
    return f"Originals (next to the file, *.old-…): {o} · Copies of each version ({fh_dir(state)}): {c}"


# ----- the index: which files, which versions -----
def _fh_index_path() -> Path:
    return fh_dir() / "index.json"


def _fh_stored_path(v: dict, d: Path | None = None) -> Path:
    """Where a version's copy is: in v/ — or in originals/v/, which the daily clean-up never looks in (the only original there
    is: a crontab has no file to keep one beside)."""
    d = d or fh_dir()
    own = d / "originals" / "v" / v["stored"]
    return own if os.path.exists(own) else d / "v" / v["stored"]


_FH_SECRET_SEEN: dict = {}


def fh_secret_path(path: str) -> bool:
    """Passwords, logins, keys and root's private copies: never copied into the history (it lives in your home
    folder and goes into config backups — a root-only secret would end up readable by your user).
    Remembered per path: every load of the history asks it for each entry, and writing all job files loads it hundreds
    of times — minutes with a long history (2026-12-22). SSH keys are looked at each time (their .pub may come later)."""
    p = str(path)
    if Path(p).parent == SSH_DIR:
        return _fh_secret_path(p)
    key = (p, str(HOME), str(CONFIG_DIR), str(BR_SECRET_DIR), str(CRED_DIR), str(ROOT_REP_DIR), str(ROOT_SYNC_STATE_DIR),
           str(OUTBOX_BASE), str(ROOT_LIB_DIR))     # (folders tests move: never an answer for another one)
    hit = _FH_SECRET_SEEN.get(key)
    if hit is None:
        if len(_FH_SECRET_SEEN) > 100000:
            _FH_SECRET_SEEN.clear()
        hit = _FH_SECRET_SEEN[key] = _fh_secret_path(p)
    return hit


def _fh_secret_path(p: str) -> bool:
    # (/etc/wireguard written out: WG_DIR lives in a module that may not be installed)
    dirs = (BR_SECRET_DIR, CRED_DIR, ROOT_REP_DIR, Path("/etc/wireguard"), ROOT_SYNC_STATE_DIR, OUTBOX_BASE)
    name = secret_base_name(os.path.basename(p))
    try:   # (your settings folder's own secrets — the same rule config backups use — and SSH private keys)
        rel = Path(p).relative_to(CONFIG_DIR).parts
        if cfgbak_is_secret(rel[:-1], name):
            return True
    except ValueError:
        pass
    if Path(p).parent == SSH_DIR and (name.startswith("id_") and not name.endswith(".pub") or
                                      os.path.exists(p + ".pub")):
        return True
    return any(p.startswith(str(d).rstrip("/") + "/") for d in dirs) or \
        p.endswith((".pass", ".env", ".cred", ".key", ".repo", ".psk", ".rclone.conf")) or \
        (name == "rclone.conf" and not p.startswith(str(HOME).rstrip("/") + "/")) or \
        (p.startswith(str(ROOT_LIB_DIR).rstrip("/") + "/") and "backrest" in name)   # (older ones held logins)


FH_STORED_GLOB = "'" + "[0-9]" * 8 + "-" + "[0-9]" * 6 + "-*'"      # (the same names for the clean-up script: never another file's)
FH_STORED_RE = re.compile(r"\d{8}-\d{6}-[0-9a-f]{10}(-\d+)?")


def _fh_entry_ok(v) -> bool:
    """A version record the app could have written: its copy's name exactly as the app makes them (never a path —
    a crafted index from an archive made the app delete files elsewhere: "stored": "../../x")."""
    return isinstance(v, dict) and isinstance(v.get("path", ""), str) and \
        (v.get("stored") is None or (isinstance(v["stored"], str) and FH_STORED_RE.fullmatch(v["stored"]) is not None))


def _fh_beside_ok(path: str, beside) -> bool:
    """An "original kept beside" record: only <that same file>.old-<time>, never anything else."""
    return isinstance(beside, str) and beside.startswith(path + ".old-") and "/" not in beside[len(path):]


def fh_load(d: Path | None = None) -> dict:
    """The index of the copies folder (or of another one, d)."""
    d = d or fh_dir()
    try:
        idx = json.loads((d / "index.json").read_text())
    except (OSError, ValueError):
        idx = {}
    if not isinstance(idx, dict):   # (damaged: never a crash, never history quietly stopping)
        idx = {}
    if not isinstance(idx.get("files"), dict):
        idx["files"] = {}
    if not isinstance(idx.get("versions"), list):
        idx["versions"] = []
    idx["versions"] = [v for v in idx["versions"] if _fh_entry_ok(v)]
    idx["files"] = {k: r for k, r in idx["files"].items() if isinstance(k, str) and isinstance(r, dict)}
    for k, r in idx["files"].items():
        if r.get("beside") and not _fh_beside_ok(k, r["beside"]):
            r["beside"] = ""
    if any(fh_secret_path(v.get("path", "")) for v in idx["versions"]) or any(fh_secret_path(k) for k in idx["files"]):
        # copies of secrets an older version kept: removed
        for v in idx["versions"]:
            if fh_secret_path(v.get("path", "")) and v.get("stored"):
                with contextlib.suppress(OSError):
                    _fh_stored_path(v, d).unlink()
        idx["versions"] = [v for v in idx["versions"] if not fh_secret_path(v.get("path", ""))]
        idx["files"] = {k: r for k, r in idx["files"].items() if not fh_secret_path(k)}
        with contextlib.suppress(Exception):
            fh_save(idx, d)
    idx["versions"] = [v for v in idx["versions"] if v.get("stored") is None or os.path.exists(_fh_stored_path(v, d))]
    return idx


def fh_kept_versions() -> dict[str, str]:
    """Every kept version in the copies folder (and in the default one, when it's another): {where its copy is: which file it's
    a version of}. (A folder that can't be opened has none to name: os.path.exists, as Path.exists raises there.)"""
    return {str(_fh_stored_path(v, d)): str(v.get("path") or "") for d in {fh_dir(), FH_DIR_DEFAULT}
            for v in (fh_load(d)["versions"] if os.path.exists(d / "index.json") else []) if v.get("stored")}


def fh_own_files(d: Path) -> list[Path]:
    """What file history itself wrote in a copies folder — it may be a folder of yours with other things in it."""
    out = [d / "index.json"]
    for v in (d / "v", d / "originals" / "v"):
        with contextlib.suppress(OSError):
            out += sorted(p for p in v.iterdir() if FH_STORED_RE.fullmatch(p.name))
    return out


def fh_save(idx: dict, d: Path | None = None) -> None:
    d = d or fh_dir()
    try:
        d.mkdir(parents=True, exist_ok=True)
        os.chmod(d, 0o700)
        fd, tmp = tempfile.mkstemp(dir=d, prefix=".index-", suffix=".tmp")    # (two windows: each its own)
        with os.fdopen(fd, "w") as fh:
            json.dump(idx, fh, indent=1)
        os.replace(tmp, d / "index.json")
    except OSError:
        pass


def fh_label(path: str) -> str:
    return FH_PSEUDO.get(path, path.replace(str(HOME), "~", 1) if path.startswith(str(HOME) + "/") else path)


def _fh_is_root_path(path: str) -> bool:
    if path == "crontab:root":
        return True
    if path in FH_PSEUDO:
        return False
    return not path.startswith(str(HOME) + "/")


FH_ROOT_FILES = (FSTAB_PATH, CRYPTTAB_PATH, SMB_CONF, SMB_SHARES_CONF, NFS_EXPORTS_FILE)


def _fh_root_may_read(path: str) -> bool:
    """May root read this for the history (a copy of it becomes yours)? Only files backupmanager writes as root, and their kept
    originals: the index that names them is a file of yours."""
    return not fh_secret_path(path) and (
        roots_place(path, ROOT_LIB_DIR, _LEGACY_ROOT_LIB_DIR, SYSTEMD_SYSTEM_DIR, read=True) or
        not os.path.islink(path) and re.sub(r"\.old-\d{8}-\d{6}$", "", path) in map(str, FH_ROOT_FILES))


def fh_read(path: str) -> bytes | None:
    """The file as it is now (None = it doesn't exist). Root-only files are read with `sudo -n cat`."""
    if path in FH_PSEUDO:
        ok, text = crontab_read(path == "crontab:root")
        return text.encode("utf-8", "surrogateescape") if ok and text.strip() else None
    p = Path(path)
    try:
        return p.read_bytes()
    except FileNotFoundError:
        return None
    except PermissionError:
        r = subprocess.run(["sudo", "-n", "cat", "--", path], capture_output=True) if _fh_root_may_read(path) else None
        return r.stdout if r and r.returncode == 0 else None
    except OSError:
        return None


def _fh_mode(path: str) -> int:
    """Its permissions — for one that isn't there (or can't be looked at): private, unless it's of a kind everyone reads."""
    try:
        return os.stat(path).st_mode & 0o7777
    except OSError:
        return 0o644 if path == "/etc/fstab" or _fh_is_unit(path) else 0o600


def _fh_is_unit(path: str) -> bool:
    return Path(path).suffix in (".service", ".timer", ".path", ".mount", ".socket")


def fh_original_mode(path: str, idx: dict) -> int:
    """The permissions to put an original back with: the file's own now, or — when it's gone — those it had when it was kept."""
    if not os.path.exists(path):
        v = next((v for v in idx["versions"] if v["path"] == path and v["kind"] == "original"), None)
        if v and isinstance(v.get("mode"), int):
            return v["mode"]
        with contextlib.suppress(OSError):
            return os.stat((idx["files"].get(path) or {}).get("beside") or "").st_mode & 0o7777
    return _fh_mode(path)


def _fh_tool_made(path: str) -> bool:
    """Files backupmanager writes from a job's settings (scripts, units): there's no 'before backupmanager' original."""
    if path in _gen_db().get("hashes", {}):
        return True
    p = Path(path)
    name = p.name
    if str(p).startswith(str(SCRIPTS_DIR) + "/") or str(p).startswith(str(ROOT_LIB_DIR) + "/"):
        return True
    return p.parent in (SYSTEMD_USER_DIR, Path("/etc/systemd/system")) and (
        name.startswith(("rclone-", "backupmanager-", "restic-backup-", "rclone-tui-")) or "-backup-" in name)


def _fh_stamp() -> str:
    return time.strftime("%Y%m%d-%H%M%S")


def _fh_store(idx: dict, path: str, data: bytes, kind: str, why: str, only: bool = False) -> dict:
    """only: the one original there is (nothing is kept beside the file)."""
    sha = hashlib.sha256(data).hexdigest()
    vdir = fh_dir() / "originals" / "v" if only else fh_dir() / "v"
    vdir.mkdir(parents=True, exist_ok=True)
    os.chmod(fh_dir(), 0o700)
    vid = f"{_fh_stamp()}-{sha[:10]}"
    n = 0
    while (vdir / vid).exists():
        n += 1
        vid = f"{_fh_stamp()}-{sha[:10]}-{n}"
    fd = os.open(vdir / vid, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
    with os.fdopen(fd, "wb") as fh:
        fh.write(data)
    v = {"id": vid, "path": path, "when": time.time(), "why": why, "sha": sha, "size": len(data),
         "mode": _fh_mode(path) if path not in FH_PSEUDO else 0o600, "kind": kind, "stored": vid}
    idx["versions"].append(v)
    return v


def _fh_beside(path: str, root: bool) -> str:
    """Copy the original next to the file as <name>.old-<time>. Returns the copy's path ('' when it failed)."""
    dest = f"{path}.old-{_fh_stamp()}"
    try:
        if root:
            ok = subprocess.run(["sudo", "-n", "cp", "-p", path, dest], capture_output=True).returncode == 0
            _run_quiet(["sudo", "-n", "sync", "--", dest, os.path.dirname(dest)], timeout=60)      # (it's the only original there is)
        else:
            shutil.copy2(path, dest)
            fsync_folder(dest, os.path.dirname(dest))
            ok = True
    except OSError:
        ok = False
    return dest if ok else ""


FH_FAILED: list[tuple[str, str]] = []      # (path, why) of copies that couldn't be kept — said by the app, then emptied


def fh_copies_problem(state: dict | None = None) -> str:
    """Why copies can't be kept now ('' = they can). A copies folder you chose is made when you choose it: one that isn't there is on a drive
    or share that's away — making it would put your copies on this disk, under an empty mount point (r2-config-3)."""
    d = fh_dir(state)
    if not d.exists():
        return "" if d == FH_DIR_DEFAULT else f"the copies folder {d} isn't there — is its drive or share connected?"
    if not os.access(d, os.W_OK | os.X_OK):
        return f"the copies folder {d} can't be written"
    return ""


def fh_keep(path, why: str = "", new: bytes | str | None = None, only_look: bool = False) -> str:
    """Call BEFORE backupmanager changes (or deletes) a file. Keeps the original and a copy of this version.
    new: what's about to be written — nothing is kept when it's the same. Returns a short note ('' = nothing kept).
    only_look: a copy you asked for, nothing is about to change — a file that isn't there is never noted as "made by
    backupmanager" (putting that "original" back emptied a crontab you made later, your own lines too).
    Never raises: keeping a copy must not stop the change itself — but one that couldn't be kept is never quiet (r2-app-b-11, r2-config-3):
    in FH_FAILED (the app says it) and the activity log."""
    try:
        return _fh_keep(str(path), why or "changed by backupmanager", new, only_look)
    except Exception as e:  # noqa: BLE001
        reason = str(e) if isinstance(e, FhCantKeep) else (getattr(e, "strerror", None) or str(e) or type(e).__name__)
        FH_FAILED.append((str(path), reason))
        with contextlib.suppress(Exception):
            log_activity("Changed files", f"⚠️ No copy kept of {fh_label(str(path))}", f"{why}: {reason}".strip(": "))
        return ""


class FhCantKeep(Exception):
    """The copies folder can't take a copy now (its reason is the message)."""


def _fh_unreadable(path: str) -> bool:
    """fh_read gave nothing — but is something there that it couldn't read (a root-only file without cached sudo, a
    crontab that couldn't be listed)? Then it must never be recorded as "made by backupmanager": putting the original
    back would remove a file that was there before."""
    if path in FH_PSEUDO:
        return not crontab_read(path == "crontab:root")[0]
    try:
        os.lstat(path)
        return True
    except FileNotFoundError:
        return False
    except OSError:            # (a folder on the way it may not open: can't tell — so never "it's new")
        return True


def _fh_keep(path: str, why: str, new, only_look: bool = False) -> str:
    s = fh_settings()
    if s["orig"] == "none" and s["copies"] == "none":
        return ""
    if isinstance(new, str):
        new = new.encode("utf-8", "surrogateescape")
    name = os.path.basename(path)
    if path.startswith(str(fh_dir()) + "/") or any(x in name for x in (".old-", ".hand-edited-", ".bak", ".tmp",
                                                                       ".restore-tmp")):
        return ""                 # copies of copies: no
    if fh_secret_path(path):
        return ""                 # secrets: never copied into your home folder
    bad = fh_copies_problem()
    if bad:
        raise FhCantKeep(bad)
    data = fh_read(path)
    with FH_LOCK:
        idx = fh_load()
        rec = idx["files"].get(path)
        root = _fh_is_root_path(path)
        if data is None:
            if rec is None and (only_look or _fh_unreadable(path)):
                return ""      # (there, but unreadable now, or nothing's about to make it: nothing recorded — never taken for a file it made)
            if rec is None:    # backupmanager is about to create it: putting the original back = removing it
                idx["files"][path] = {"first": time.time(), "created": True, "root": root}
                fh_save(idx)
            return ""
        if new is not None and data == new:
            return ""
        sha = hashlib.sha256(data).hexdigest()
        notes = []
        if rec is None:
            made = _fh_tool_made(path)
            rec = idx["files"][path] = {"first": time.time(), "created": made, "root": root,
                                        "orig_sha": None if made else sha}
            if not made:
                if s["orig"] != "none" and path not in FH_PSEUDO:
                    rec["beside"] = _fh_beside(path, root)
                    if rec["beside"]:
                        notes.append(f"original kept as {os.path.basename(rec['beside'])}")
                only = s["orig"] != "none" and not rec.get("beside")
                if s["copies"] != "none" or only:
                    _fh_store(idx, path, data, "original", "the original, before backupmanager changed it", only)
                    notes.append("copy saved")
                fh_save(idx)
                if notes:
                    log_activity("Changed files", f"Kept the original of {fh_label(path)}", why)
                return "; ".join(notes)
        if s["copies"] == "none":
            return ""
        last = next((v for v in reversed(idx["versions"]) if v["path"] == path), None)
        if last and last["sha"] == sha:
            return ""
        _fh_store(idx, path, data, "before", why)
        fh_save(idx)
        return "copy saved"


def fh_keep_many(paths, why: str) -> None:
    for p in paths:
        fh_keep(p, why)


def fh_version_data(v: dict) -> bytes | None:
    if not v.get("stored"):
        return None
    try:
        return _fh_stored_path(v).read_bytes()
    except OSError:
        return None


def fh_original_data(path: str, idx: dict | None = None) -> tuple[bytes | None, str]:
    """The original (before backupmanager): (data, where from). (None, 'created') = backupmanager made the file."""
    idx = idx or fh_load()
    rec = idx["files"].get(path) or {}
    if rec.get("created"):
        return None, "created"
    v = next((v for v in idx["versions"] if v["path"] == path and v["kind"] == "original"), None)
    if v:
        d = fh_version_data(v)
        if d is not None:
            return d, "copies folder"
    if rec.get("beside"):
        d = fh_read(rec["beside"])
        if d is not None:
            return d, rec["beside"]
    return None, ""


# ----- which files this page shows -----
def fh_known_files(state: dict) -> list[dict]:
    """Every config file backupmanager changed or manages: [{path, what, root, owner}] (owner = job title or '')."""
    rows: dict[str, dict] = {}

    def add(path: str, what: str, owner: str = "", root: bool | None = None) -> None:
        if path and path not in rows:
            rows[path] = {"path": path, "what": what, "owner": owner,
                          "root": _fh_is_root_path(path) if root is None else root}
    for kind, job in all_jobs(state):
        try:
            for x in job_artifacts(state, kind, job)["files"]:
                if x["exists"] and not x["secret"]:
                    add(x["path"], x["what"], job_title(kind, job), x["root"])
        except Exception:  # noqa: BLE001
            continue
    try:
        add(str(rclone_config_path()), "rclone remotes (rclone.conf)")
    except Exception:  # noqa: BLE001
        debug_swallowed("fh_known_files: rclone.conf")
    add("/etc/fstab", "mounts at start-up (fstab)", root=True)
    if shutil.which("crontab"):
        add("crontab:user", "your crontab")
    for f in autostart_rc_files():
        if f.exists():
            add(str(f), "shell start-up file")
    idx = fh_load()
    for p, rec in idx["files"].items():
        add(p, "changed by backupmanager", root=rec.get("root"))
    out = []
    for p, r in rows.items():
        vers = [v for v in idx["versions"] if v["path"] == p]
        rec = idx["files"].get(p) or {}
        if p not in idx["files"] and not vers and not (p in FH_PSEUDO or os.path.exists(p) or r["root"]):
            continue
        r.update({"versions": vers, "rec": rec, "last": max((v["when"] for v in vers), default=0)})
        out.append(r)
    out.sort(key=lambda r: (-r["last"], r["path"]))
    return out


# ----- what a restore would change, and what it would break -----
_SYSTEMD_SECTIONS = {"Unit", "Service", "Timer", "Install", "Mount", "Automount", "Path", "Socket", "Interface",
                     "Peer"}


def _fh_names(path: str, text: str) -> dict[str, str]:
    """The things a file defines that other files can use: {name: how others refer to it}."""
    names: dict[str, str] = {}
    base = os.path.basename(path)
    for line in text.splitlines():
        s = line.strip()
        if not s or s.startswith(("#", ";")):
            continue
        m = re.match(r"^\[([^\]]+)\]$", s)
        if m and m.group(1) not in _SYSTEMD_SECTIONS:
            n = m.group(1)
            names[n] = f"{n}:" if base == "rclone.conf" else n          # rclone remotes are used as "name:"
            continue
        if base == "config" and ".ssh" in path:
            m = re.match(r"(?i)^host\s+(.+)$", s)
            if m:
                for h in m.group(1).split():
                    if "*" not in h and "?" not in h:
                        names[h] = h
        elif base == "fstab":
            parts = s.split()
            if len(parts) >= 2 and parts[1].startswith("/"):
                names[parts[1]] = parts[1]
        elif path in FH_PSEUDO and CRON_MARK in s:
            jid = s.rsplit(CRON_MARK, 1)[1].strip()
            names[f"cron line of sync job {jid}"] = CRON_MARK + jid
    return names


def _fh_search_places(state: dict, skip: str) -> list[tuple[str, str]]:
    """(label, path) of every file that could use a name: scripts, units, ssh config, rclone.conf."""
    places: dict[str, str] = {}
    for d, pats in ((SYSTEMD_USER_DIR, ("*.service", "*.timer", "*.path", "*.mount")),
                    (SCRIPTS_DIR, ("*.sh",)), (ROOT_LIB_DIR, ("*.sh",)),
                    (Path("/etc/systemd/system"), ("backupmanager-*", "rclone-*", "*-backup-*"))):
        if d.is_dir():
            for pat in pats:
                for p in d.glob(pat):
                    if ".old-" not in p.name and ".hand-edited-" not in p.name:
                        places[str(p)] = fh_label(str(p))
    for p in (SSH_DIR / "config",):
        places[str(p)] = fh_label(str(p))
    try:
        places[str(rclone_config_path())] = "rclone.conf"
    except Exception:  # noqa: BLE001
        pass
    for kind, job in all_jobs(state):
        try:
            for x in job_artifacts(state, kind, job)["files"]:
                if not x["secret"]:
                    places.setdefault(x["path"], fh_label(x["path"]))
        except Exception:  # noqa: BLE001
            pass
    places.pop(skip, None)
    return [(lbl, p) for p, lbl in places.items()]


def _fh_owner(state: dict, path: str) -> str:
    for kind, job in all_jobs(state):
        try:
            if any(x["path"] == path for x in job_artifacts(state, kind, job)["files"]):
                return job_title(kind, job)
        except Exception:  # noqa: BLE001
            continue
    return ""


def fh_impact(state: dict, path: str, cur: bytes | None, new: bytes | None, when: float | None = None) -> dict:
    """What putting `new` back in place of `cur` does: the differences, what stops working, what else changed then.
    new None = the file is removed (backupmanager created it)."""
    ct = (cur or b"").decode(errors="replace")
    nt = (new or b"").decode(errors="replace")
    diff = "".join(difflib.unified_diff(ct.splitlines(True), nt.splitlines(True), "now (will be replaced)",
                                        "after the restore" if new is not None else "after the restore (removed)",
                                        n=2))
    warnings: list[str] = []
    cur_names, new_names = _fh_names(path, ct), _fh_names(path, nt)
    gone = {n: ref for n, ref in cur_names.items() if n not in new_names}
    back = [n for n in new_names if n not in cur_names]
    uses: dict[str, list[str]] = {}
    if gone:
        for lbl, p in _fh_search_places(state, path):
            text = (fh_read(p) or b"").decode(errors="replace")
            for n, ref in gone.items():
                if ref in text:
                    uses.setdefault(n, []).append(lbl)
        blob = json.dumps({k: state.get(k) for k in ("mounts", "syncs", "restic_jobs", "backup_jobs", "ssh_hosts")},
                          default=str, ensure_ascii=False)
        for n, ref in gone.items():
            if ref in blob:
                uses.setdefault(n, []).append("backupmanager's own job settings")
        for n, ref in gone.items():
            who = uses.get(n)
            if who:
                warnings.append(f"'{n}' is in the current file but NOT in the version you're putting back. These "
                                f"use it and will stop working (or fail to start): {', '.join(sorted(set(who)))}.")
    if back:
        warnings.append("These come back with the restore (they're not in the current file): " + ", ".join(back))
    unit = _fh_is_unit(path)
    if new is None:
        what = "unit" if unit else "file"
        warnings.insert(0, f"backupmanager created this {what} — there was no file before, so putting the original "
                           f"back REMOVES it" + (", after stopping and disabling the unit." if unit else ".")
                        + " Anything that runs or reads it stops working.")
        base = Path(path).name
        for lbl, p in _fh_search_places(state, path):
            text = (fh_read(p) or b"").decode(errors="replace")
            if base in text or path in text:
                warnings.append(f"{lbl} refers to {base} and will break.")
    elif cur is None:
        warnings.insert(0, "The file doesn't exist right now — the restore creates it again.")
    if unit and new is not None:
        warnings.append("It's a systemd unit: after the restore, systemd re-reads its units (daemon-reload). A "
                        "running service keeps the old settings until it's restarted.")
    owner = _fh_owner(state, path)
    if owner:
        warnings.append(f"This file belongs to {owner}. backupmanager writes it from the job's settings, so saving "
                        "that job again replaces your restored version — tick 'keep this version' below to stop that "
                        "(✋ the job then keeps your file).")
    together: list[dict] = []
    if when:
        idx = fh_load()
        for v in idx["versions"]:
            if v["path"] != path and v.get("stored") and abs(v["when"] - when) <= FH_TOGETHER_SECS:
                together.append(v)
        # (one version of each file, the nearest in time: with every one of them put back in turn, the newest won)
        near: dict[str, dict] = {}
        for v in together:
            if v["path"] not in near or abs(v["when"] - when) < abs(near[v["path"]]["when"] - when):
                near[v["path"]] = v
        together = list(near.values())
    if together:
        warnings.append("These files were changed in the same step and may need to go back too, or they won't match: "
                        + ", ".join(sorted({fh_label(v['path']) for v in together})) + ".")
    return {"diff": diff, "warnings": warnings, "owner": owner, "together": together, "gone": list(gone),
            "unit": unit}


def fh_restore_steps(path: str, data: bytes | None, mode: int) -> tuple[list[list[str]], str]:
    """Root files: the commands that put `data` back (shown and run in the terminal). Returns (steps, temp file)."""
    unit = _fh_is_unit(path)
    if path == "crontab:root":
        tmp = fh_dir() / f"restore-{_fh_stamp()}.txt"
        fd = os.open(tmp, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
        with os.fdopen(fd, "wb") as fh:
            fh.write(data or b"")
        return [["sudo", "crontab", "-u", "root", str(tmp)]], str(tmp)
    if data is None:
        steps = []
        if unit:
            steps.append(["sudo", "systemctl", "disable", "--now", Path(path).name])
        steps.append(["sudo", "rm", "-f", path])
        if unit:
            steps.append(["sudo", "systemctl", "daemon-reload"])
        return steps, ""
    fh_dir().mkdir(parents=True, exist_ok=True)
    tmp = fh_dir() / f"restore-{_fh_stamp()}-{Path(path).name}"
    fd = os.open(tmp, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
    with os.fdopen(fd, "wb") as fh:
        fh.write(data)
    # (beside its place, on the disk, then over the old one: as root_install does it, in steps you can read)
    new = f"{path}.bm-new"
    steps = [["sudo", "install", "-D", "-m", f"{mode & 0o7777:o}", "-o", "root", "-g", "root", str(tmp), new],
             ["sudo", "sync", new], ["sudo", "mv", "-fT", new, path], ["sudo", "sync", os.path.dirname(path)]]
    if unit:
        steps.append(["sudo", "systemctl", "daemon-reload"])
    return steps, str(tmp)


def fh_restore_user(path: str, data: bytes | None, mode: int) -> tuple[bool, str]:
    """Put a user file (or your crontab) back. The current version is kept first, so this can be undone."""
    fh_keep(path, "before putting an earlier version back", data)
    unit = _fh_is_unit(path)
    try:
        if path == "crontab:user":
            r = subprocess.run(["crontab", "-"], input=data or b"", capture_output=True)      # (byte for byte: an old comment may not be UTF-8)
            crontab_to_disk()
            return r.returncode == 0, (r.stderr.decode(errors="replace") or "Your crontab was put back.").strip()
        p = Path(path)
        if data is None:
            if unit:
                run_systemctl_user("disable", "--now", p.name)
            p.unlink(missing_ok=True)
            if unit:
                run_systemctl_user("daemon-reload")
            return True, f"Removed {fh_label(path)}" + (" (stopped and disabled first)." if unit else ".")
        there = own_link_target(p)    # (a link into your dotfiles folder stays a link: the file it leads to is put back)
        put_file(there or p, data, mode & 0o7777 or 0o600, link=False)
        if unit:
            run_systemctl_user("daemon-reload")
        return True, f"Put back {fh_label(path)}" + (f" (in {there}, where its link leads)." if there else ".")
    except OSError as e:
        return False, f"Couldn't write {fh_label(path)}: {e.strerror or e}"


# ----- deleting copies and originals, and the time limits -----
def fh_delete_version(v: dict) -> None:
    with FH_LOCK:
        idx = fh_load()
        idx["versions"] = [x for x in idx["versions"] if x["id"] != v["id"]]
        if v.get("stored"):
            _fh_stored_path(v).unlink(missing_ok=True)
        fh_save(idx)


def fh_delete_beside(path: str) -> tuple[bool, str]:
    with FH_LOCK:
        idx = fh_load()
        rec = idx["files"].get(path) or {}
        b = rec.get("beside")
        if not b:
            return True, "No original is kept next to this file."
        if rec.get("root"):
            ok = os.path.normpath(b) == b and subprocess.run(["sudo", "-n", "rm", "-f", "--", b], capture_output=True).returncode == 0
        else:
            try:
                Path(b).unlink(missing_ok=True)
                ok = True
            except OSError:
                ok = False
        if ok:
            rec["beside"] = ""
            rec["beside_deleted"] = time.time()
            fh_save(idx)
        return ok, (f"Deleted {b}." if ok else f"Couldn't delete {b} (root file — sudo needed).")


def fh_purge(state: dict | None = None, asked: bool = False) -> int:
    """Clear copies and originals that are past their time limit. Returns how many went. Not asked (it runs by itself): only when
    the date can be trusted."""
    s = fh_settings(state)
    if not asked and not clock_steady():
        return 0
    n = 0
    now = time.time()
    with FH_LOCK:
        idx = fh_load()

        def only_original(v: dict) -> bool:     # (nothing beside the file, and you didn't delete that one: this is THE original)
            r = idx["files"].get(v.get("path", "")) or {}
            return s["orig"] != "none" and v.get("kind") == "original" and not r.get("beside") and not r.get("beside_deleted")
        keep = []
        for v in idx["versions"]:
            only = only_original(v)
            days = s["orig_days"] if only and s["orig"] == "days" else \
                s["copies_days"] if not only and s["copies"] == "days" else 0      # (0: kept)
            if days and v["when"] < now - days * 86400:
                if v.get("stored"):
                    _fh_stored_path(v).unlink(missing_ok=True)
                n += 1
                continue
            keep.append(v)
            if only and v.get("stored") and not (fh_dir() / "originals" / "v" / v["stored"]).exists():
                with contextlib.suppress(OSError):      # (kept among the copies until now: out of the daily clean-up's way)
                    (fh_dir() / "originals" / "v").mkdir(parents=True, exist_ok=True)
                    os.replace(fh_dir() / "v" / v["stored"], fh_dir() / "originals" / "v" / v["stored"])
        idx["versions"] = keep
        fh_save(idx)
        paths = [p for p, r in idx["files"].items() if r.get("beside") and (
            s["orig"] == "none" or (s["orig"] == "days" and r.get("first", now) < now - s["orig_days"] * 86400))]
    for p in paths:
        ok, _m = fh_delete_beside(p)
        n += ok
    return n


def fh_dir_for(want: Path) -> Path:
    """The folder the copies really go in when you choose this one: itself when it's new, empty or already holds backupmanager's
    copies — else a folder of their own inside it (it's made private, and old copies in it are cleared every day: never among
    your own files)."""
    want = Path(os.path.abspath(want))
    if want == FH_DIR_DEFAULT or not want.is_dir() or not any(want.iterdir()):
        return want
    try:
        idx = json.loads((want / "index.json").read_text())
    except (OSError, ValueError):
        idx = None
    if isinstance(idx, dict) and isinstance(idx.get("files"), dict) and isinstance(idx.get("versions"), list):
        return want
    return want / "backupmanager-file-history"


def fh_move_copies(old: Path, new: Path) -> str:
    """Bring the kept originals and copies along to another folder (one that already has some: both are kept, and of each file the
    original that was kept first stays its original). The old folder's go only when all of them are in the new one.
    Raises OSError — then the old folder is as it was."""
    with FH_LOCK:
        a = fh_load(old)
        new.mkdir(mode=0o700, parents=True, exist_ok=True)
        if old.is_dir() and os.path.samefile(old, new):      # (the same folder by another name, a link: "the old ones" are the only ones)
            return ""
        if not a["files"] and not a["versions"]:
            return f"⚠ The copies in {old} have no readable list (index.json), so they stay there." if any((old / "v").glob("*")) else ""
        b = fh_load(new)
        have = {(v.get("id"), v.get("path")) for v in b["versions"]}
        bring = [v for v in a["versions"] if (v.get("id"), v.get("path")) not in have]
        for v in [v for v in bring if v.get("stored")]:
            src = _fh_stored_path(v, old)
            dst = new / src.relative_to(old)
            dst.parent.mkdir(parents=True, exist_ok=True)
            shutil.copy2(src, dst)
        later = {}         # (path: whose original isn't the first one)
        for p, r in a["files"].items():
            if p not in b["files"]:
                b["files"][p] = r
                continue
            first = r.get("first", 0) <= b["files"][p].get("first", 0)
            later[p] = b["versions"] if first else bring
            if first:
                b["files"][p] = r
        for p, vers in later.items():
            for v in vers:
                if v.get("path") == p and v.get("kind") == "original":
                    v["kind"] = "before"
        b["versions"] = sorted(b["versions"] + bring, key=lambda v: v.get("when", 0))
        fh_save(b, new)
        got = fh_load(new)
        if len(got["versions"]) != len(b["versions"]) or set(got["files"]) != set(b["files"]):
            raise OSError(errno.EIO, "not all of them could be written there")
        there = {(v.get("id"), v.get("path")): _fh_stored_path(v, new) for v in got["versions"] if v.get("stored")}
        for v in [v for v in a["versions"] if v.get("stored")]:
            src, dst = _fh_stored_path(v, old), there.get((v.get("id"), v.get("path")))
            if dst is not None and src.exists() and not os.path.samefile(src, dst):     # (its "v" may be a link to this one)
                src.unlink(missing_ok=True)
        (old / "index.json").unlink(missing_ok=True)
        for d in (old / "v", old / "originals" / "v", old / "originals", old):
            with contextlib.suppress(OSError):
                d.rmdir()      # (only when nothing else is in it)
        return f"Moved the copies to {new}."


def fh_install_timer(state: dict) -> tuple[bool, str]:
    """A plain user timer that clears copies past their time limit, even when backupmanager isn't opened."""
    s = fh_settings(state)
    svc = SYSTEMD_USER_DIR / f"{FH_CLEAN_TIMER}.service"
    tmr = SYSTEMD_USER_DIR / f"{FH_CLEAN_TIMER}.timer"
    script = SCRIPTS_DIR / f"{FH_CLEAN_TIMER}.sh"
    if s["copies"] != "days":
        run_systemctl_user("disable", "--now", f"{FH_CLEAN_TIMER}.timer")
        for f in (svc, tmr, script):
            f.unlink(missing_ok=True)
        run_systemctl_user("daemon-reload")
        return True, "No automatic clean-up of copies (" + ("kept forever)." if s["copies"] == "forever"
                                                            else "copies are off).")
    v = shlex.quote(str(fh_dir() / "v"))
    try:
        SYSTEMD_USER_DIR.mkdir(parents=True, exist_ok=True)
        script.parent.mkdir(parents=True, exist_ok=True)
        put_file(script, "#!/bin/bash\n# Auto-generated by backupmanager: deletes copies of changed files older "
                          f"than {s['copies_days']} days.\n# The originals next to the files (*.old-…) are NOT "
                          "touched by this script.\n"
                          + CLOCK_BASH + f"bm_clock_steady {shlex.quote(str(CLOCK_NOTE))} || exit 0   # (the date jumped: nothing goes for its age)\n"
                          f"[ -d {v} ] && find {v} -maxdepth 1 -type f -name {FH_STORED_GLOB} -mtime +{s['copies_days'] - 1} -delete\nexit 0\n", 0o700)
        put_file(svc, f"[Unit]\nDescription=backupmanager: delete copies of changed files older than "
                       f"{s['copies_days']} days\n\n[Service]\nType=oneshot\nExecStart=/bin/bash {script}\n", None)
        put_file(tmr, "[Unit]\nDescription=backupmanager: delete old copies of changed files\n\n[Timer]\n"
                       "OnStartupSec=3min\nOnCalendar=daily\nPersistent=true\n\n[Install]\nWantedBy=timers.target\n", None)
    except OSError as e:
        return False, f"Couldn't write the clean-up timer: {e.strerror}"
    run_systemctl_user("daemon-reload")
    ok, out = run_systemctl_user("enable", "--now", f"{FH_CLEAN_TIMER}.timer")
    return ok, (f"Clean-up timer on: copies older than {s['copies_days']} days are deleted daily." if ok else out)


def fh_version_line(v: dict) -> str:
    kind = {"original": "🟢 original (before backupmanager)", "before": "before a change",
            "manual": "saved by you", "restore": "before a restore"}.get(v["kind"], v["kind"])
    return f"{time.strftime('%Y-%m-%d %H:%M', time.localtime(v['when']))} · {kind} · {v['size']} bytes · {v['why'][:60]}"
