# =========================================================================================
# --- SHARED HELPERS: settings file, systemctl, clipboard, (the firewall page and Samba/NFS sharing are modules) ---
# =========================================================================================


def run_systemctl_system_enabled(unit: str) -> bool:
    try:
        return subprocess.run(["systemctl", "is-enabled", "--quiet", unit], timeout=10).returncode == 0
    except (OSError, subprocess.TimeoutExpired):
        return False


def run_systemctl_system_active(unit: str) -> bool:
    try:
        return subprocess.run(["systemctl", "is-active", "--quiet", unit], timeout=10).returncode == 0
    except (OSError, subprocess.TimeoutExpired):
        return False


def check_runtime_environment(view_id: str | None = None) -> list[str]:
    """Non-package problems a binary check can't see (kernel features, session bus)."""
    problems: list[str] = []
    startup = view_id is None
    if (startup or view_id in ("view-mounts", "view-syncs", "view-settings", "view-restic", "view-logs",
                               "view-cfgbak")) \
            and shutil.which("systemctl"):
        try:
            res = subprocess.run(
                ["systemctl", "--user", "show-environment"], capture_output=True, text=True, timeout=5
            )
            if res.returncode != 0:
                problems.append(
                    "No systemd user session reachable (systemctl --user failed). Mounts, the sync "
                    "daemon and backup timers won't work. Log in via a full session, or run "
                    "'loginctl enable-linger $USER' and re-login."
                )
        except Exception:
            pass
    if startup and shutil.which("loginctl"):
        try:
            res = subprocess.run(
                ["loginctl", "show-user", os.environ.get("USER", ""), "-p", "Linger", "--value"],
                capture_output=True, text=True, timeout=5,
            )
            if res.returncode == 0 and res.stdout.strip() == "no":
                problems.append(
                    "User lingering is off: mounts, the sync daemon and backup timers only run while "
                    "you're logged in. Enable with 'sudo loginctl enable-linger $USER' if this is a server."
                )
        except Exception:
            pass
    if view_id == "view-mounts" and not Path("/dev/fuse").exists():
        problems.append("/dev/fuse is missing (FUSE kernel module not loaded, or running in a container).")
    if view_id == "view-zfs" and shutil.which("zfs") and not Path("/dev/zfs").exists():
        problems.append("/dev/zfs is missing: the ZFS kernel module isn't loaded (try 'sudo modprobe zfs').")
    return problems


def _remember_state(state: dict) -> dict:
    _NOTIFY_STATE.clear()
    _NOTIFY_STATE.update({"notify": state.get("notify") or {}})
    return state


def private_config_dir() -> None:
    """Your settings folder (jobs, plans, logins in state.json) is yours only: 0700, and state.json 0600 — made
    readable by others by older versions and some umasks. Never raises."""
    try:
        CONFIG_DIR.mkdir(mode=0o700, parents=True, exist_ok=True)
        if not CONFIG_DIR.is_symlink() and CONFIG_DIR.stat().st_uid == os.getuid() and \
                CONFIG_DIR.stat().st_mode & 0o077:
            os.chmod(CONFIG_DIR, 0o700)
        for f in CONFIG_DIR.glob(".state-*.tmp"):       # (left by a save that was killed: the whole settings, unseen)
            with contextlib.suppress(OSError):
                if time.time() - f.stat().st_mtime > 3600:
                    f.unlink()
        for f in (CONFIG_DIR / "run" / "backupmanager-env").glob("*.env"):   # (.104/.105 left these on disk)
            if time.time() - f.stat().st_mtime > 86400:
                f.unlink()
        for f in [STATE_FILE, *CONFIG_DIR.glob("state.corrupt-*.json")]:
            if f.is_file() and not f.is_symlink() and f.stat().st_mode & 0o077:
                os.chmod(f, 0o600)
    except OSError:
        pass


def job_scripts_on_disk() -> bool:
    """Job scripts an older version wrote (settings that lost their jobs — an unreadable file — still have them)."""
    return any(True for g in ("restic-backup-*.sh", "borg-backup-*.sh", "kopia-backup-*.sh", "tar-backup-*.sh",
                              "rclone-sync-*.sh") for _f in SCRIPTS_DIR.glob(g))


STATE_JOB_LISTS = ("syncs", "restic_jobs", "backup_jobs", "backrest_jobs", "replications", "snapshot_jobs",
                   "mounts", "cfgbak_jobs", "monitors", "ssh_hosts", "rehearsals", "pbs_jobs", "discovered_sync_units")


# (by name, never "everything that starts with keep_": keep_low is a choice in words, and was made a number at every load)
KEEP_COUNTS = ("keep_last", "keep_hourly", "keep_daily", "keep_weekly", "keep_monthly", "keep_yearly", "keep_deleted_days")


def _job_repair(k: str, j: dict) -> tuple[str, list[str]]:
    """One job's fields: (why it can't be used at all or "", the fields put right). A damaged "keep" number becomes
    "keep everything" — a guess there would delete backups."""
    need = {"restic_jobs": ("name", "repo"), "backup_jobs": ("name", "repo", "engine"), "backrest_jobs": ("name", "uri"),
            "syncs": ("source", "dest"), "mounts": ("name", "mount_point")}.get(k, ())
    for f in need:
        if not isinstance(j.get(f), str) or not j[f].strip():
            return f"no usable '{f}'", []
    if k == "backup_jobs" and j["engine"] not in ("borg", "kopia", "tar"):
        return f"unknown kind '{j['engine']}'", []
    fixed: list[str] = []
    if not need:
        return "", fixed
    if k in ("restic_jobs", "backup_jobs"):
        src = j.get("sources")
        if src is not None and not (isinstance(src, list) and all(isinstance(x, str) for x in src)):
            j["sources"] = [x for x in src if isinstance(x, str)] if isinstance(src, list) else []
            fixed.append("sources")
        if not j.get("sources"):
            j.pop("sources", None)
            if not isinstance(j.get("source"), str) or not j["source"]:
                return "no usable folders", []
    if "schedule" in j and not isinstance(j["schedule"], str):
        j["schedule"] = "0 * * * *" if k == "syncs" else "daily"
        fixed.append("schedule")
    for f, kind in (("extra_repos", dict), ("extra_dests", dict), ("pre_steps", dict), ("added_paths", str), ("maps", dict)):
        if f in j and not (isinstance(j[f], list) and all(isinstance(x, kind) for x in j[f])):
            j[f] = [x for x in j[f] if isinstance(x, kind)] if isinstance(j[f], list) else []
            fixed.append(f)
    for f in ("limits", "retention", "env"):
        if f in j and not isinstance(j[f], dict):
            j[f] = {}
            fixed.append(f)
    if "excludes" in j and not isinstance(j["excludes"], (str, list)):
        j["excludes"] = [] if k == "backrest_jobs" else ""
        fixed.append("excludes")
    for f in [f for f in KEEP_COUNTS if f in j]:
        try:
            int(j[f] if j[f] != "" else 0)
        except (TypeError, ValueError, OverflowError):
            j[f] = -1 if k == "restic_jobs" else 100000
            fixed.append(f)
    return "", fixed


def state_repair_types(data: dict) -> list[str]:
    """Settings that are valid JSON but damaged inside ("syncs": null, a job that isn't an object, "notify": "x"):
    each part of the wrong kind goes back to its default (said in the activity log) — never a crash at every start,
    timer and alert. Returns what was put right."""
    fixed = []
    for k, dv in DEFAULT_STATE.items():
        if k in data and isinstance(dv, (list, dict)) and not isinstance(data[k], type(dv)):
            data[k] = copy.deepcopy(dv)
            fixed.append(k)
    # (settings not in DEFAULT_STATE that start-up code reads by kind: a list where an object belongs crashed every start)
    if "plugins_enabled" in data and not isinstance(data["plugins_enabled"], list):
        data.pop("plugins_enabled")   # (gone, not []: the first start then turns on what this computer uses)
        fixed.append("plugins_enabled")
    for k, kind, dv in (("local_plugins", dict, {}), ("official_off", list, []), ("discord_webhook", str, "")):
        if k in data and not isinstance(data[k], kind):
            data[k] = copy.deepcopy(dv)
            fixed.append(k)
    n = data.get("notify")
    if isinstance(n, dict) and "channels" in n and (not isinstance(n["channels"], list)
                                                    or not all(isinstance(c, str) for c in n["channels"])):
        n["channels"] = [c for c in n["channels"] if isinstance(c, str)] if isinstance(n["channels"], list) else []
        fixed.append("notify.channels")
    for k in STATE_JOB_LISTS:
        v = data.get(k)
        if k in data and not isinstance(v, list):
            data[k] = []
            fixed.append(k)
        elif isinstance(v, list) and not all(isinstance(x, dict) for x in v):
            data[k] = [x for x in v if isinstance(x, dict)]
            fixed.append(k)
        for j in list(data.get(k) or []):      # (one damaged field in one job stopped every start of the app)
            why, put = _job_repair(k, j)
            if why:      # (kept, and said by the Doctor — never dropped unseen)
                data[k].remove(j)
                if not isinstance(data.get("set_aside"), list):
                    data["set_aside"] = []
                data["set_aside"].append({"list": k, "job": j, "why": why})
            if why or put:
                fixed.append(f"{k}: {j.get('label') or j.get('name') or j.get('id') or '?'} ({why or ', '.join(put)})")
    if fixed:
        with contextlib.suppress(Exception):      # (said once, not at every read: the every-minute monitor filled the activity log with it)
            mark, said = CONFIG_DIR / ".repaired", hashlib.md5("|".join(fixed).encode("utf-8", "replace")).hexdigest()
            if not mark.exists() or mark.read_text() != said:
                mark.write_text(said)
                log_activity("Settings", "Damaged parts of the settings file were set back to empty", ", ".join(fixed))
    return fixed


def load_state() -> dict:
    private_config_dir()
    scrub_activity_log()
    if STATE_FILE.exists():
        try:
            blob = STATE_FILE.read_bytes()
        except OSError as e:
            # (a read error — a bad sector, a full or vanished disk: never treated as "no settings" — a save would
            # overwrite the real file with an empty setup. Said, and the app stops. Only the READING is judged here:
            # a write that fails further down (a migration on a full disk) isn't "couldn't read")
            print(f"ERROR: couldn't read {STATE_FILE}: {e.strerror or e} - nothing was changed. Check the disk, then "
                  "start backupmanager again.", file=sys.stderr)
            raise SystemExit(1)
        try:
            raw = json.loads(blob.decode("utf-8"))
            # ([] / null / bytes that aren't text — a bad sector: as unreadable as broken JSON)
            if not isinstance(raw, dict):
                raise json.JSONDecodeError("not a settings object", "", 0)
        except (json.JSONDecodeError, UnicodeDecodeError):
            # Keep the broken file instead of silently overwriting it on the next save
            # (restic jobs are not re-discoverable from disk).
            backup = STATE_FILE.with_name(f"state.corrupt-{int(time.time())}.json")
            with contextlib.suppress(FileNotFoundError):   # (another process moved it aside first)
                STATE_FILE.rename(backup)
            print(f"WARNING: {STATE_FILE} was unreadable; moved to {backup}", file=sys.stderr)
        else:
            global LOADED_SETTINGS_FORMAT
            try:
                LOADED_SETTINGS_FORMAT = int(raw.get("settings_format") or 0)
            except (TypeError, ValueError):
                LOADED_SETTINGS_FORMAT = 0
            data = {**copy.deepcopy(DEFAULT_STATE), **raw}
            _state_base_set(data, blob.decode("utf-8"))
            state_repair_types(data)
            for s in data.get("syncs", []):
                if "mode" not in s:
                    s["mode"] = "oneway"
            normalize_sync_jobs(data)
            if [s.pop("_mode_fixed") for s in data.get("syncs", []) if isinstance(s, dict) and "_mode_fixed" in s]:
                with contextlib.suppress(OSError):
                    save_state(data)
            merge_measured(data)
            try:
                if not SELF_TEST and migrate_alert_channels(data):     # old single webhook / per-job URLs → named Discord channels
                    with contextlib.suppress(OSError):
                        save_state(data)
            except OSError:
                pass   # (it couldn't write the channel files — a full disk: tried again at the next start)
            return _remember_state(data)
    fresh = copy.deepcopy(DEFAULT_STATE)
    # a new setup has nothing old to put right — but one whose settings file was unreadable still has the scripts
    # and units older versions wrote: that one isn't stamped (it goes through the fix-ups like any old setup)
    if not list(CONFIG_DIR.glob("state.corrupt-*.json")) and not job_scripts_on_disk():
        fresh["settings_format"] = SETTINGS_FORMAT
    return _remember_state(fresh)


# What the daily health check measures goes into a file of its own (the review of .249): the check runs for a while,
# and saving the whole settings file from its copy would undo a job you added meanwhile — and the app's next save
# would undo the check's sizes. Each writes only its own; loading takes the newest of each.
MEASURED_FILE = CONFIG_DIR / "measured.json"
MEASURED_KEYS = ("repo_sizes", "src_sizes")


def _read_measured() -> dict:
    try:
        d = json.loads(MEASURED_FILE.read_text())
        return d if isinstance(d, dict) else {}
    except (OSError, ValueError):
        return {}


def merge_measured(state: dict) -> None:
    """The daily check's measurements into the settings just loaded: per job, the newer one wins."""
    m = _read_measured()
    if not m:
        return
    for key in MEASURED_KEYS:
        for k, e in (m.get(key) or {}).items():
            mine = state.setdefault(key, {})
            if isinstance(e, dict) and float(e.get("time") or 0) > float((mine.get(k) or {}).get("time") or 0):
                mine[k] = e
    if "limit_alerted" in m:                  # (only the daily check sends these)
        state["limit_alerted"] = dict(m.get("limit_alerted") or {})


def save_measured(state: dict, alerted_only: bool = False) -> None:
    """The daily check's measurements and storage-limit alert steps — never the rest of the settings."""
    private_config_dir()
    m = _read_measured()
    if not alerted_only:
        for key in MEASURED_KEYS:
            m[key] = state.get(key) or {}
    m["limit_alerted"] = state.get("limit_alerted") or {}
    fd, tmp = tempfile.mkstemp(dir=CONFIG_DIR, prefix=".measured-", suffix=".tmp")
    try:
        with os.fdopen(fd, "w") as fh:
            fh.write(json.dumps(m, indent=1))
        os.replace(tmp, MEASURED_FILE)
    except OSError:
        with contextlib.suppress(OSError):
            os.unlink(tmp)


# The settings as this program last read or wrote them: (the file's text, what it meant in memory then). A file that
# says something else at the next save was changed by someone else meanwhile — another window, a timer.
# One for each settings object in use (a timer's code may read a second one while the app holds its own: reading must
# never make the app's older one look up to date), the newest last.
_STATE_BASES: list[tuple[dict, str, dict]] = []
_STATE_LOCK = threading.RLock()


def _state_base_set(state: dict, text: str) -> None:
    with _STATE_LOCK:
        _STATE_BASES[:] = [b for b in _STATE_BASES if b[0] is not state][-30:] + [(state, text, json.loads(text))]


def _state_base(state: dict) -> tuple[str, dict] | None:
    """What these settings were at their last read or save (one made from a read object, like a restored config
    backup's: the newest read)."""
    for obj, text, mem in reversed(_STATE_BASES):
        if obj is state:
            return text, mem
    return _STATE_BASES[-1][1:] if _STATE_BASES else None


def _item_key(x) -> str | None:
    """What a job or host is known by in its list (two engines may have a job of the same name)."""
    if isinstance(x, dict):
        for k in ("id", "plan_id", "name", "host"):
            if isinstance(x.get(k), (str, int)) and x.get(k) != "":
                return f"{k}={x[k]}|{x.get('engine', '')}"
    return None


def merge_settings(base, mine, theirs, path: str = ""):
    """Both sides' changes since `base`: what only one of them changed is taken from that one — item by item in lists of
    jobs, so a job added in one window isn't lost (nor a removed one brought back) by a save in the other. Where both
    changed the same thing, this window's counts."""
    if mine == base:
        return theirs
    if theirs == base or mine == theirs:
        return mine
    if isinstance(mine, dict) and isinstance(theirs, dict):
        b = base if isinstance(base, dict) else {}
        out = {}
        for k in [*mine, *(k for k in theirs if k not in mine)]:
            if k in mine and k in theirs:
                out[k] = merge_settings(b.get(k), mine[k], theirs[k], f"{path}.{k}")
            elif k in mine:
                if k not in b or mine[k] != b[k]:     # (theirs dropped it: gone, unless changed here)
                    out[k] = mine[k]
            elif k not in b or theirs[k] != b[k]:
                out[k] = theirs[k]
        return out
    if isinstance(mine, list) and isinstance(theirs, list):
        b = base if isinstance(base, list) else []
        keys = [[_item_key(x) for x in lst] for lst in (b, mine, theirs)]
        if all(None not in ks and len(set(ks)) == len(ks) for ks in keys) and (mine or theirs):
            bd, md, td = ({k: x for k, x in zip(ks, lst)} for ks, lst in zip(keys, (b, mine, theirs)))
            out = []
            for k in [*md, *(k for k in td if k not in md)]:
                if k in md and k in td:
                    out.append(merge_settings(bd.get(k), md[k], td[k], path))
                elif k in md:
                    if k not in bd or md[k] != bd[k]:
                        out.append(md[k])
                elif k not in bd or td[k] != bd[k]:
                    out.append(td[k])
            return out
    return mine


def _take_in_place(old, new):
    """Put merged settings into the objects the pages hold: a job a page is working on must stay the one in the settings
    (a copy in its place, and what the page changes next would be saved nowhere)."""
    if isinstance(old, dict) and isinstance(new, dict):
        for k in [k for k in old if k not in new]:
            del old[k]
        for k, v in new.items():
            old[k] = _take_in_place(old[k], v) if k in old else v
        return old
    if isinstance(old, list) and isinstance(new, list):
        mine = {k: x for x in old if (k := _item_key(x)) is not None}
        old[:] = [_take_in_place(mine.pop(_item_key(x)), x) if _item_key(x) in mine else x for x in new]
        return old
    return new


# --- A FILE PUT IN PLACE: the one way, for everything a job, an alert, a login or a restore needs ---
# Seen with real power cuts (2026-12-17): the settings were whole, but every script, unit and password file written in the 15 seconds before
# was there with nothing in it. systemd calls an empty unit "masked": the job never ran again and nobody was told. So: written beside
# its place, flushed, moved over the old one, the folder flushed. Yours with put_file, root's with root_install (the same steps).
# Logs, caches and notes a job makes again by itself don't need it: every flush waits for the disk.
def fsync_folder(*paths) -> None:
    """These folders (that's where a new or renamed file's name is) or files, on the disk. One that can't be flushed is left."""
    for p in paths:
        with contextlib.suppress(OSError):
            fd = os.open(p, os.O_RDONLY | getattr(os, "O_NONBLOCK", 0))
            try:
                os.fsync(fd)
            finally:
                os.close(fd)


def own_link_target(path) -> str | None:
    """A file of yours that's a link (a dotfiles folder, say) and leads to a file of yours in your home: where it leads, so what's
    put back goes there and the link stays. Anything else (a link elsewhere, to nothing, to a folder, or not a link): None — then
    the link itself is replaced by a plain file, as before."""
    try:
        if not os.path.islink(path):
            return None
        real = os.path.realpath(path)
        st = os.stat(real)
    except OSError:
        return None
    home = os.path.realpath(HOME)
    if not stat.S_ISREG(st.st_mode) or st.st_uid != os.geteuid() or not real.startswith(home + os.sep):
        return None
    return real


def put_file(path, data: str | bytes, mode: int | None = 0o600, link: bool = True) -> None:
    """A file put in place whole, or not at all, with its rights from the start: a full disk, a kill or a power cut leaves the old one;
    a script that's running goes on in its old one (bash reads it as it goes). What's there already is only flushed. Raises OSError.
    mode None: as it is now (a new one 644). link: one that's a link stays a link, and what it leads to is replaced."""
    raw = data if isinstance(data, bytes) else data.encode("utf-8", "surrogateescape")
    path = os.path.realpath(path) if link else os.path.abspath(path)
    if path == os.devnull:      # (a unit somebody masked by hand: it stays masked)
        return
    folder = os.path.dirname(path)
    os.makedirs(folder, exist_ok=True)
    try:
        st = os.lstat(path)
    except FileNotFoundError:
        st = None
    if mode is None:
        mode = st.st_mode & 0o7777 if st else 0o644
    if st and st.st_size == len(raw) and st.st_mode == 0o100000 | mode and st.st_uid == os.geteuid():
        with contextlib.suppress(OSError):
            if Path(path).read_bytes() == raw:
                fsync_folder(path, folder)
                return
    fd, tmp = tempfile.mkstemp(prefix=os.path.basename(path)[:50] + ".tmp-", dir=folder)      # (0600)
    try:
        with os.fdopen(fd, "wb") as fh:
            fh.write(raw)
            os.fchmod(fh.fileno(), mode)
            fh.flush()
            os.fsync(fh.fileno())
        os.replace(tmp, path)
    except BaseException:
        with contextlib.suppress(OSError):
            os.unlink(tmp)
        raise
    fsync_folder(folder)


def flush_units(folder) -> None:
    """After systemd switched units on or off: the links it made in this folder, on the disk too."""
    fsync_folder(*Path(folder).glob("*.wants"), folder)


def save_state(state: dict) -> None:
    """Save the settings. If the file changed since this program last read it (another window is open, a timer saved),
    both sides' changes are kept — the last save used to win, and a job added in the other window was gone."""
    if SELF_TEST:       # (r2-state-updates-2: "see whether it works here" only looks — whatever a page or a timer would save)
        return
    private_config_dir()
    with _STATE_LOCK:
        lk = None
        try:
            lk = open(CONFIG_DIR / ".state.lock", "a")
            for _ in range(100):            # (10 seconds at most: a stuck one never blocks saving)
                try:
                    fcntl.flock(lk, fcntl.LOCK_EX | fcntl.LOCK_NB)
                    break
                except OSError:
                    time.sleep(0.1)
        except OSError:
            pass
        try:
            _save_state_locked(state)
        finally:
            if lk:
                lk.close()


def take_in_settings(state: dict) -> None:
    """What another window saved meanwhile, taken in before work over all jobs: a job removed there was written and switched on again."""
    with contextlib.suppress(OSError, ValueError):
        text = STATE_FILE.read_text()
        base = _state_base(state)
        if base and text != base[0]:
            theirs = json.loads(text)
            if isinstance(theirs, dict):
                _take_in_place(state, merge_settings(base[1], json.loads(json.dumps(state)), theirs))
                _state_base_set(state, text)


def _save_state_locked(state: dict) -> None:
    try:
        old_text = STATE_FILE.read_text() if STATE_FILE.exists() else ""
    except OSError:
        old_text = ""
    base = _state_base(state)
    if old_text and base and old_text != base[0]:
        with contextlib.suppress(ValueError):
            theirs = json.loads(old_text)
            if isinstance(theirs, dict):
                _take_in_place(state, merge_settings(base[1], json.loads(json.dumps(state)), theirs))
    text = json.dumps(state, indent=2)
    # (a temporary file of its own — two saves at once never mix — created yours-only (0600) from the start)
    fd, tmp = tempfile.mkstemp(dir=CONFIG_DIR, prefix=".state-", suffix=".tmp")
    try:
        with os.fdopen(fd, "w") as fh:
            fh.write(text)
            # (on the disk before it takes the old one's place: a power cut right after a save can't leave an
            # empty or half-written settings file — every job, destination and setting is in it)
            fh.flush()
            os.fsync(fh.fileno())
        os.replace(tmp, STATE_FILE)
        fsync_folder(CONFIG_DIR)      # (the rename itself)
    except BaseException:
        with contextlib.suppress(OSError):
            os.unlink(tmp)
        raise
    _state_base_set(state, text)
    if old_text and old_text != text:
        try:
            _log_state_changes(old_text, state)   # 🕘 Activity Log: what changed, with the copy from before
        except Exception:  # noqa: BLE001 — the log must never break saving
            debug_swallowed("save_state: activity log")


def get_rclone_remotes_detailed() -> list[dict]:
    if not shutil.which("rclone"):
        return []
    try:   # (rclone 1.68+: exact — a remote's name may have spaces, and --long adds its description)
        res = subprocess.run(["rclone", "listremotes", "--json"], capture_output=True, text=True, timeout=30)
        rows = json.loads(res.stdout) if res.returncode == 0 else None
        if isinstance(rows, list):
            return [{"name": str(r.get("name", "")).rstrip(":") + ":", "type": r.get("type") or "Configured Remote"}
                    for r in rows if isinstance(r, dict) and r.get("name")]
    except (OSError, ValueError, TypeError, subprocess.SubprocessError):
        pass
    try:
        res = subprocess.run(
            ["rclone", "listremotes", "--long"], capture_output=True, text=True, check=True, timeout=30
        )
        remotes = []
        for line in res.stdout.splitlines():
            line = line.strip()
            if not line or ":" not in line:
                continue
            rname, rest = line.split(":", 1)         # (no ":" in a remote's name; spaces there may be)
            parts = rest.split()
            remotes.append({"name": rname.strip() + ":", "type": parts[0] if parts else "Configured Remote"})
        return remotes
    except Exception:
        try:
            res = subprocess.run(
                ["rclone", "listremotes"], capture_output=True, text=True, check=True, timeout=30
            )
            return [{"name": r.strip(), "type": "Configured Remote"} for r in res.stdout.splitlines() if r.strip()]
        except Exception:
            return []


def run_systemctl_user(*args: str) -> tuple[bool, str]:
    try:
        res = subprocess.run(
            ["systemctl", "--user", *args], capture_output=True, text=True, timeout=60
        )
        if _DEBUG_HOOK and args and args[0] not in ("is-active", "is-enabled", "show", "status", "list-timers",
                                                    "list-units", "list-unit-files", "cat"):
            _DEBUG_HOOK(["systemctl", "--user", *args], res.returncode, (res.stdout + res.stderr) if res.returncode else "")
        if args and args[0] in ("enable", "disable", "daemon-reload"):
            flush_units(SYSTEMD_USER_DIR)
        return res.returncode == 0, (res.stdout + res.stderr).strip()
    except Exception as e:
        return False, str(e)


def run_systemctl_user_enabled_system(unit: str) -> str:
    """'yes' / 'no' for a system unit's start-at-boot state."""
    try:
        res = subprocess.run(["systemctl", "is-enabled", unit], capture_output=True, text=True, timeout=10)
    except (OSError, subprocess.TimeoutExpired):
        return "?"
    return "yes" if res.stdout.strip() in ("enabled", "enabled-runtime") else "no"


def run_systemctl_system_status(unit: str) -> str:
    try:
        res = subprocess.run(
            ["systemctl", "is-active", unit], capture_output=True, text=True
        )
        # (no answer, only an error — the system's manager can't be reached: not known, never "inactive")
        return res.stdout.strip() or ("unknown" if (res.stderr or "").strip() else "inactive")
    except Exception:
        return "unknown"


def unit_states(units: list[str], user: bool = True) -> dict[str, dict]:
    """The state of many units in one go: {unit: {"ActiveState", "UnitFileState"}}. (One systemctl per job stopped the screen for
    seconds with many jobs.)"""
    out: dict[str, dict] = {}
    for i in range(0, len(units), 150):
        rc, text = _run_quiet(["systemctl", *(["--user"] if user else []), "show", "-p", "Id,ActiveState,UnitFileState", "--",
                               *units[i:i + 150]], timeout=30)
        for b in text.split("\n\n") if rc == 0 else []:
            d = dict(ln.split("=", 1) for ln in b.splitlines() if "=" in ln)
            if d.get("Id"):
                out[d["Id"]] = d
    return out


def get_restic_timer_status(slug: str, states: dict | None = None) -> dict:
    timer_name = f"restic-backup-{slug}.timer"
    service_name = f"restic-backup-{slug}.service"
    timer_path = SYSTEMD_USER_DIR / timer_name
    installed = timer_path.exists()
    # (one systemctl call, not three: this runs for every job each time the page is refreshed)
    if states and timer_name in states and service_name in states:
        tm, sv = states[timer_name], states[service_name]
    else:
        _ok, out = run_systemctl_user("show", "-p", "ActiveState,UnitFileState", "--", timer_name, service_name)
        blocks = [dict(line.split("=", 1) for line in b.splitlines() if "=" in line) for b in out.split("\n\n")]
        tm, sv = (blocks + [{}, {}])[:2]
    timer_active, timer_enabled = tm.get("ActiveState", ""), tm.get("UnitFileState", "")
    svc_active = sv.get("ActiveState", "")
    return {
        "installed": installed,
        "timer_name": timer_name,
        "service_name": service_name,
        "timer_active": timer_active or "inactive",
        "timer_enabled": timer_enabled or "disabled",
        "svc_active": svc_active or "inactive",
    }


def graphical_session() -> str:
    """'wayland', 'x11' or '' (SSH / console: no clipboard tool can reach your desktop)."""
    if os.environ.get("WAYLAND_DISPLAY"):
        return "wayland"
    if os.environ.get("DISPLAY"):
        return "x11"
    return ""


def _clipboard_backends() -> list[tuple[str, list[str], list[str], list[str]]]:
    """(name, copy cmd, read-back cmd, primary-selection cmd) usable in this session, best first."""
    out = []
    session = graphical_session()
    if session == "wayland" and shutil.which("wl-copy"):
        out.append(("wl-copy", ["wl-copy"], ["wl-paste", "--no-newline"], ["wl-copy", "--primary"]))
    if os.environ.get("DISPLAY"):  # also XWayland: X tools work there, but come second
        if shutil.which("xclip"):
            out.append(("xclip", ["xclip", "-selection", "clipboard"], ["xclip", "-selection", "clipboard", "-o"],
                        ["xclip", "-selection", "primary"]))
        if shutil.which("xsel"):
            out.append(("xsel", ["xsel", "--clipboard", "--input"], ["xsel", "--clipboard", "--output"],
                        ["xsel", "--primary", "--input"]))
    if sys.platform == "darwin" and shutil.which("pbcopy"):
        out.append(("pbcopy", ["pbcopy"], ["pbpaste"], []))
    return out


def write_system_clipboard(text: str) -> tuple[str, bool]:
    """Copy text and read it back. Returns (backend, verified).

    The clipboard tools fork a helper that keeps serving the text; its output must go to
    /dev/null (an inherited pipe made the call hang, the terminal got stray output) and it gets
    its own session so quitting the TUI doesn't take the clipboard contents with it.
    """
    data = text.encode("utf-8")
    quiet = {"stdout": subprocess.DEVNULL, "stderr": subprocess.DEVNULL, "start_new_session": True}
    for name, copy_cmd, read_cmd, primary_cmd in _clipboard_backends():
        try:
            subprocess.run(copy_cmd, input=data, check=True, timeout=3, **quiet)
            got = subprocess.run(read_cmd, stdin=subprocess.DEVNULL, capture_output=True, timeout=3).stdout
        except Exception:
            continue
        if got.rstrip(b"\n") == data.rstrip(b"\n"):
            if primary_cmd:  # middle-click paste too; best effort
                try:
                    subprocess.run(primary_cmd, input=data, timeout=3, **quiet)
                except Exception:
                    pass
            return name, True
    return "OSC-52", False


def clipboard_result_message(what: str, backend: str, verified: bool) -> tuple[str, str]:
    """(message, severity) telling the user honestly whether the copy really happened."""
    if verified:
        return f"📋 Copied {what} to the clipboard ({backend}, checked).", "information"
    session = graphical_session()
    if session:
        tool = "wl-clipboard" if session == "wayland" else "xclip"
        return (f"⚠️ Couldn't confirm {what} was copied: no working clipboard tool for your {session} session. "
                f"Install '{tool}' (or use 🖥️ Show in Terminal and copy it with the mouse).", "warning")
    return (f"⚠️ {what.capitalize()} was sent with OSC 52, which only some terminals accept (kitty, WezTerm, foot, "
            "iTerm2, Windows Terminal, tmux with set-clipboard on; not GNOME Terminal/Konsole by default). Over "
            "SSH no desktop clipboard is reachable — if paste is empty, use 🖥️ Show in Terminal and copy it "
            "with the mouse.", "warning")


# ----- ufw: where a rule goes (docs/DECISIONS.md "The order of ufw's rules"). Core: sharing and WireGuard open ports too -----
# The first rule that fits a connection decides, and ufw itself adds at the end. So:
#  1. One rule per port, protocol and sender: a new one replaces it.
#  2. What is about LESS (one sender, one port) stands above what is about more and includes it: "allow 192.168.1.5" above
#     "deny everyone", "limit 22/tcp" above "allow 22".
#  3. A ban (deny, reject) stays above every allow and limit (both let in) it touches, unless rule 2 says otherwise.
#  4. A new ban goes above every allow and limit it touches: it blocks what you said it blocks, at once.
UFW_ACTIONS = ("allow", "limit", "deny", "reject")
UFW_LETS_IN = ("allow", "limit")
UFW_ANY = {4: "0.0.0.0/0", 6: "::/0"}


def _ufw_ports(proto: str, port: str) -> list[tuple[str, int, int]]:
    """"80,443" or "8000:8100" or "any" → [(tcp or udp, first, last)]."""
    spans = []
    for p in port.split(","):
        lo, _, hi = p.partition(":")
        spans.append((0, 65535) if not lo.isdecimal() else (int(lo), int(hi or lo)))
    return [(pr, *s) for pr in (("tcp", "udp") if proto == "any" else (proto,)) for s in spans]


def ufw_read_rules(root: str = "/") -> dict | None:
    """ufw's own rules in their order, also while it's off: {4: [rule, …], 6: [rule, …]} (6 only where ufw does IPv6). None:
    they couldn't be read. A rule of an app profile with several lines is one rule ("n": its lines)."""
    six = True
    with contextlib.suppress(OSError):
        m = re.findall(r"^\s*IPV6=[\"']?(\w+)", (Path(root) / "etc/default/ufw").read_text(errors="replace"), re.M)
        six = not m or m[-1].lower() != "no"
    out: dict = {}
    for fam, name in ((4, "user.rules"), (6, "user6.rules")):
        if fam == 6 and not six:
            break
        rc, text = _run_quiet(["sudo", "-n", "cat", str(Path(root) / "etc/ufw" / name)], timeout=15)
        if rc != 0 or "### RULES ###" not in text:
            return None
        rules = ufw_parse_rules(text, fam)
        if rules is None:
            return None
        out[fam] = rules
    return out


def ufw_parse_rules(text: str, fam: int) -> list[dict] | None:
    """The "### tuple ###" lines of user.rules: action proto port to sport from [app sapp] in_eth0 comment=hex."""
    rules: list[dict] = []
    for ln in text.splitlines():
        if not ln.startswith("### tuple ###"):
            continue
        w, _, note = ln[len("### tuple ###"):].partition(" comment=")
        f = w.split()
        if len(f) not in (6, 7, 8, 9):
            return None
        way = f.pop() if len(f) in (7, 9) else "in"
        app, sapp = (f[6], f[7]) if len(f) == 8 else ("-", "-")
        act, _, log = f[0].partition("_")
        try:
            src = ipaddress.ip_network(f[5], strict=False)
            note = bytes.fromhex(note.strip()).decode("utf-8", "replace")
        except ValueError:
            return None
        r = {"act": act, "log": log, "proto": f[1], "port": f[2], "src": src, "app": "" if app == "-" else app.replace("%20", " "),
             "note": note, "n": 1, "ports": _ufw_ports(f[1], f[2]), "in": way.split("_")[0] == "in" and ":" not in act,
             # (about one address, card or source port of this computer's: never the whole of a rule made here)
             "part": f[3] != UFW_ANY[fam] or f[4] != "any" or "_" in way or sapp != "-", "id": (f[3], f[4], app, sapp, way)}
        last = rules[-1] if rules else None
        if last and r["app"] and (last["id"], last["src"], last["act"]) == (r["id"], src, act):
            last["n"] += 1
            last["ports"] += r["ports"]
        else:
            rules.append(r)
    return rules


def ufw_app_ports(name: str, root: str = "/") -> list[list[tuple[str, int, int]]]:
    """The ports of an app profile ("Samba"), one list for each line ufw makes of it; []: not found."""
    for f in sorted((Path(root) / "etc/ufw/applications.d").glob("*")):
        here = False
        with contextlib.suppress(OSError):
            for ln in f.read_text(errors="replace").splitlines():
                if ln.strip().startswith("["):
                    here = ln.strip().strip("[]").lower() == name.lower()
                elif here and re.match(r"\s*ports\s*=", ln):
                    return [_ufw_ports(part.partition("/")[2].strip() or "any", part.partition("/")[0].strip())
                            for part in ln.split("=", 1)[1].strip().split("|")]
    return []


def _ufw_touch(a: dict, b: dict) -> bool:
    """Is there a connection both rules are about?"""
    return a["src"].overlaps(b["src"]) and (not a["ports"] or not b["ports"] or any(
        p == q and lo <= hi2 and lo2 <= hi for p, lo, hi in a["ports"] for q, lo2, hi2 in b["ports"]))


def _ufw_holds(big: dict, small: dict) -> bool:
    """Is every connection of `small` one of `big` too?"""
    if big["part"] or not small["src"].subnet_of(big["src"]):
        return False
    if not small["ports"]:      # (a profile whose file isn't there)
        return bool(big["app"]) and big["app"].lower() == small["app"].lower()
    return all(any(p == q and lo <= lo2 and hi2 <= hi for p, lo, hi in big["ports"]) for q, lo2, hi2 in small["ports"])


def _ufw_same(a: dict, b: dict) -> bool:
    """ufw's own "the same rule": all but the action, the logging and the note."""
    return a["in"] and not a["part"] and a["src"] == b["src"] and a["app"].lower() == b["app"].lower() and \
        (bool(b["app"]) or (a["proto"], a["port"]) == (b["proto"], b["port"]))


def ufw_rule_says(r: dict) -> str:
    what = r["app"] or (r["port"] + ("" if r["proto"] == "any" else f"/{r['proto']}"))
    return f"{r['act']} {what} from {'anywhere' if r['src'].prefixlen == 0 else r['src']}" + \
        (" (IPv6)" if r["src"].version == 6 and not r["src"].prefixlen else "") + (f" ({r['note']})" if r["note"] else "")


def _ufw_target(port: str, proto: str, apps: list[str] | None) -> tuple[str, str, str]:
    """(app profile, protocol, port) as ufw takes them: a service name, like http, is a port to it."""
    number = port.replace(":", "").isdecimal()
    if not number and any(port.lower() == a.lower() for a in apps or []):
        return port, "any", "any"
    served = []
    for p in () if number else ("tcp", "udp"):
        with contextlib.suppress(OSError):
            served.append((p, str(socket.getservbyname(port, p))))
    if number:
        return "", proto, port
    if not served:
        return port, "any", "any"
    if proto not in [p for p, _n in served]:
        proto = "any" if len(served) == 2 else served[0][0]
    return "", proto, served[0][1]


def _ufw_tail(app: str, proto: str, port: str, src: str) -> list[str]:
    return (["proto", proto] if proto != "any" else []) + ["from", src or "any", "to", "any"] + \
        (["app", app] if app else ["port", port] if port != "any" else [])


def ufw_rule_cmds(action: str, port: str, proto: str, src: str, note: str = "", apps: list[str] | None = None) -> list[list[str]]:
    """The commands that add one rule when ufw's rules couldn't be read (ufw_place is the one to use). An allow or limit then never
    goes above a ban: it changes the same rule in place, or goes to the end. "ufw prepend" leaves a rule for the same port,
    protocol and sender where and as it is, whatever its action ("Skipping inserting existing rule", exit 0): that one is
    deleted first (deleting one that isn't there is fine)."""
    app, pr, pt = _ufw_target(port, proto, apps)
    tail = [app] if app and not src else _ufw_tail(app, pr, pt, src)
    say = ["comment", note[:60]] if note else []
    if action in UFW_LETS_IN:
        return [["ufw", action, *tail, *say]]
    return [["ufw", "--force", "delete", a, *tail] for a in UFW_ACTIONS] + [["ufw", "prepend", action, *tail, *say]]


def _ufw_filler(fam: int, i: int) -> list[str]:
    return ["deny", "proto", "tcp", "from", f"192.0.2.{i + 1}" if fam == 4 else f"2001:db8::{i + 1:x}", "to", "any", "port", "9"]


def ufw_place(rules: dict | None, action: str, port: str, proto: str, src: str, note: str = "",
              apps: list[str] | None = None) -> dict:
    """Plan one rule, put where the order above wants it. rules: ufw_read_rules() (changed along, so several can be planned in a
    row) → {"cmds": without sudo, "undo": {command: what takes it back}, "notes": what else decides, "problem": why not}."""
    plan: dict = {"cmds": [], "undo": {}, "notes": [], "problem": ""}
    if rules is None:
        plan["cmds"] = ufw_rule_cmds(action, port, proto, src, note, apps)
        plan["notes"] = ["ufw's rules couldn't be read first: the first one that fits decides, so one further up may win over this."]
        return plan
    app, pr, pt = _ufw_target(port, proto, apps)
    say = ["comment", note[:60]] if note else []
    nets = {n.version: n for n in ([ipaddress.ip_network(src, strict=False)] if src else
                                   [ipaddress.ip_network(UFW_ANY[f]) for f in rules])}
    ban, places = action not in UFW_LETS_IN, {}
    lines = ufw_app_ports(app) if app else [_ufw_ports(pr, pt)]
    for fam, net in nets.items():
        new = {"act": action, "log": "", "proto": pr, "port": pt, "src": net, "app": app, "note": note[:60], "in": True, "part": False,
               "ports": [x for ln in lines for x in ln], "n": max(1, len(lines)), "id": ()}
        have = rules.get(fam, [])
        at = next((i for i, r in enumerate(have) if _ufw_same(r, new)), None)
        rest = [r for i, r in enumerate(have) if i != at]
        near = [(i, r) for i, r in enumerate(rest) if r["in"] and _ufw_touch(r, new)]
        pos = next((i for i, r in near if _ufw_holds(r, new) or
                    (ban and (r["act"] in UFW_LETS_IN or net.subnet_of(r["src"])))), len(rest))
        if not ban and pos < len(rest) and rest[pos]["act"] not in UFW_LETS_IN:
            # (going above the wide ban would take it above a narrower one that stands below it)
            lost = [r for i, r in near if i > pos and r["act"] not in UFW_LETS_IN and not _ufw_holds(r, new)]
            if lost:
                b = lost[0]
                how = "" if b["part"] else " (sudo " + shlex.join(["ufw", "delete", b["act"], *([b["log"]] if b["log"] else []), *_ufw_tail(
                    b["app"], "any" if b["app"] else b["proto"], b["port"], str(b["src"]) if b["src"].prefixlen else "")]) + ")"
                plan["problem"] = (f"“{ufw_rule_says(new)}” has to go above “{ufw_rule_says(rest[pos])}” to work, and then “{ufw_rule_says(b)}”, "
                                   f"which stands below that, would no longer block. Nothing was changed. Delete that last one{how}, add this "
                                   "rule, then add the ban again: a ban goes above what it blocks.")
                return plan
        stay = at is None and pos == len(rest)
        if at is not None and at <= pos and (ban or not any(at <= i < pos and r["act"] != action for i, r in near)):
            pos, stay = at, True      # (it stands right already: changed in place)
        places[fam] = (new, rest, have[at] if at is not None else None, at, pos, stay)
        for i, r in near:
            if i < pos and r["act"] != action and not (ban and r["act"] not in UFW_LETS_IN):
                plan["notes"].append(f"“{ufw_rule_says(r)}” stands above it and goes first.")
            elif i >= pos and ban and r["act"] in UFW_LETS_IN:
                plan["notes"].append(f"It goes before “{ufw_rule_says(r)}”.")
    one = all(p[5] for p in places.values())      # (nothing to move: one command for IPv4 and IPv6)

    def was(old: dict | None, tail: list[str]) -> list[str]:
        """What stood there before, as "ufw …" takes it (nothing stood there: the new rule goes away)."""
        return ["--force", "delete", action, *tail] if not old else \
            [old["act"], *([old["log"]] if old["log"] else []), *tail, *(["comment", old["note"]] if old["note"] else [])]
    if one:
        tail = _ufw_tail(app, pr, pt, src)
        plan["cmds"].append(["ufw", action, *tail, *say])
        before = {tuple(was(p[2], tail)) for p in places.values()}
        if len(before) == 1:
            plan["undo"][tuple(plan["cmds"][-1])] = ["ufw", *before.pop()]
    for fam, (new, rest, old, at, pos, stay) in places.items():
        tail = _ufw_tail(app, pr, pt, str(new["src"]))
        # ("ufw insert N" counts every line of an app profile, though "ufw status numbered" shows one number for them, and refuses an
        # N above the last number shown. IPv6's numbers go on after IPv4's)
        base = len(rules.get(4, [])) if fam == 6 else 0

        def line(i: int, rest=rest) -> int:
            return sum(r["n"] for r in rest[:i]) + 1
        if old and not stay:
            gone = ["ufw", "--force", "delete", old["act"], *([old["log"]] if old["log"] else []), *tail]
            plan["cmds"].append(gone)
            plan["undo"][tuple(gone)] = ["ufw", *(["insert", str(base + line(at))] if line(at) <= len(rest) else []), *was(old, tail)]
        add = ["ufw", action, *tail, *say]
        if not one and (stay or pos == len(rest)):
            plan["cmds"].append(add)
        elif not one:
            # (N too high for it: rules about nothing — documentation addresses — stand at the end for a moment)
            fill = [_ufw_filler(fam, i) for i in range(line(pos) - len(rest))]
            add[1:1] = ["insert", str(base + line(pos))]
            away = [["ufw", "--force", "delete", *f] for f in fill]
            plan["cmds"] += [["ufw", *f] for f in fill] + [add] + away
            plan["undo"].update({("ufw", *f): d for f, d in zip(fill, away)})
        if not one:
            plan["undo"][tuple(add)] = ["ufw", *was(old if stay else None, tail)]
        rest.insert(pos, new)
        rules[fam] = rest
    plan["notes"] = list(dict.fromkeys(plan["notes"]))
    return plan


def ufw_put_back(done: list[tuple[list[str], str]], undo: dict | None = None) -> list[list[str]]:
    """The commands that take back what was done, last first, from [(command, its output)] and the plan's "undo". Without a plan:
    they add again what "ufw delete <action> …" took away."""
    back = []
    for cmd, out in reversed(done):
        if not re.search(r"^Rules? (added|inserted|updated|deleted)", out, re.M):      # (ufw that's off says "Rules updated")
            continue
        if undo is not None:
            back += [undo[tuple(cmd)]] if tuple(cmd) in undo else []
        elif cmd[:3] == ["ufw", "--force", "delete"] and len(cmd) > 4 and cmd[3] in UFW_ACTIONS:
            back.append(["ufw"] + (["prepend"] if cmd[3] not in UFW_LETS_IN else []) + cmd[3:])
    return back


def ufw_place_all(rules: dict | None, specs: list[tuple]) -> dict:
    """Plan several rules, (action, port, protocol, sender[, note, app profiles]) each, as one change (see ufw_place)."""
    now = copy.deepcopy(rules)
    whole: dict = {"cmds": [], "undo": {}, "notes": [], "problem": "", "specs": specs}
    for s in specs:
        one = ufw_place(now, *s)
        if one["problem"]:
            return {**whole, "cmds": [], "problem": one["problem"]}
        whole["cmds"] += one["cmds"]
        whole["undo"].update(one["undo"])
        whole["notes"] += [n for n in one["notes"] if n not in whole["notes"]]
    return whole


def ufw_open_steps(ports: list[str], nets: list[str], rules: dict | None) -> list[list[str]]:
    """The steps that open ports ("445/tcp") for a share or a tunnel ("" = from anywhere), each rule where it counts. What else
    decides, or why nothing was changed, is a step that prints it."""
    plan = ufw_place_all(rules, [("allow", p.partition("/")[0], p.partition("/")[2] or "any", n) for n in nets for p in ports])
    said = [plan["problem"]] if plan["problem"] else plan["notes"]
    return [["sudo", *c] for c in plan["cmds"]] + [["printf", "%s\n", "⚠️ ufw: " + x] for x in said]


