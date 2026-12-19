# --- STALE & DUPLICATE MOUNT SCANNER, CLEANER & ROOT-CAUSE DIAGNOSTICS ---
def _decode_proc_mount_path(raw_path: str) -> str:
    return (
        raw_path.replace("\\040", " ")
        .replace("\\011", "\t")
        .replace("\\012", "\n")
        .replace("\\134", "\\")
    )


def decode_findmnt(text: str) -> str:
    """A name as `findmnt -r` writes it: a space is \\x20 and é its two bytes, \\xc3\\xa9 — put back as bytes first, then
    read as text (each \\xNN as a letter of its own made "DonnÃ©es" of "Données")."""
    raw = re.sub(rb"\\x([0-9a-fA-F]{2})", lambda m: bytes([int(m.group(1), 16)]), text.encode("utf-8", "surrogateescape"))
    return raw.decode("utf-8", "surrogateescape")


def shown_path(path: str) -> str:
    """A path for the screen: a byte that isn't text shows as ? (the terminal can't print it)."""
    return path.encode("utf-8", "replace").decode("utf-8")


def btrfs_mount_points() -> list[tuple[str, str]]:
    """(where, device) of every Btrfs mount, names put back as they are."""
    rc, out = _run_quiet(["findmnt", "-rn", "-t", "btrfs", "-o", "TARGET,SOURCE"], timeout=15)
    rows = [(ln.split() + [""])[:2] for ln in out.splitlines() if ln.strip()] if rc == 0 else []
    return [(decode_findmnt(mp), decode_findmnt(src)) for mp, src in rows]


def _proc_mounts() -> list[tuple[str, str, str]]:
    """(source, mount point, type) of everything mounted now — read from /proc, so a stale network mount
    can't hang us the way os.path.ismount() can."""
    out = []
    try:
        for line in Path("/proc/mounts").read_text(errors="replace").splitlines():
            f = line.split()
            if len(f) >= 3:
                out.append((_decode_proc_mount_path(f[0]), _decode_proc_mount_path(f[1]), f[2]))
    except OSError:
        pass
    return out


def _norm_src(src: str) -> str:
    src = (src or "").strip()
    return src.rstrip("/") if src not in ("/",) else src


def mount_conflicts(state: dict, fstab_entries: list[dict], kind: str, src: str, path: str,
                    editing: dict | None = None) -> tuple[str | None, list[str]]:
    """(why the mount point can't be used, [places the same source is already mounted]).
    Two mounts on one folder are always refused; the same source in two places is allowed after a warning."""
    path = os.path.normpath(os.path.expanduser(path or ""))
    nsrc = _norm_src(src)
    own_paths = set()
    if editing:
        own_paths.add(os.path.normpath(os.path.expanduser(editing.get("mount_point") or editing.get("file") or "")))
    clash, dups = None, []
    for m in state.get("mounts", []):
        if kind == "rclone" and editing and m.get("name") == editing.get("name"):
            continue
        mp = os.path.normpath(os.path.expanduser(m.get("mount_point", "")))
        if mp == path:
            clash = clash or f"{path} is already the mount point of the rclone mount '{m.get('name')}' ({m.get('remote')})."
        elif nsrc and _norm_src(m.get("remote", "")) == nsrc:
            dups.append(f"rclone mount '{m.get('name')}' at {mp}")
    for e in fstab_entries or []:
        if e.get("disabled") or e.get("file") in ("none", "swap"):
            continue
        if kind == "fstab" and editing and e.get("line") == editing.get("line"):
            continue
        fp = os.path.normpath(e.get("file", ""))
        if fp == path:
            clash = clash or f"{path} is already the mount point of the fstab entry for {e.get('spec')}."
        elif nsrc and _norm_src(e.get("spec", "")) == nsrc:
            dups.append(f"fstab entry at {fp}")
    for msrc, mpt, _t in _proc_mounts():
        mpt = os.path.normpath(mpt)
        if mpt == path and path not in own_paths and not clash:
            clash = f"Something is already mounted at {path} right now ({msrc}). Unmount it or pick another folder."
        elif nsrc and _norm_src(msrc) == nsrc and mpt != path and not any(mpt in d for d in dups):
            dups.append(f"mounted right now at {mpt}")
    return clash, dups



def get_fuse_rclone_mounts() -> list[dict]:
    entries: list[dict] = []
    proc_mounts = Path("/proc/mounts")
    if not proc_mounts.exists():
        return entries

    try:
        lines = proc_mounts.read_text(errors="replace").splitlines()
    except Exception:
        return entries

    for line in lines:
        parts = line.split()
        if len(parts) < 3:
            continue
        source, target_raw, fstype = parts[0], parts[1], parts[2]
        if "rclone" in fstype or "rclone" in source:
            target = _decode_proc_mount_path(target_raw)
            entries.append({
                "source": source,
                "mount_point": target,
                "fstype": fstype,
            })
    return entries


def check_mount_point_health(mount_point: str) -> tuple[str, str]:
    try:
        os.stat(mount_point)
        return "healthy", "Accessible"
    except FileNotFoundError:
        return "missing", "Directory does not exist"
    except OSError as e:
        if e.errno in (errno.ENOTCONN, errno.EIO, errno.ESTALE):
            return "stale", f"Stale FUSE endpoint ({os.strerror(e.errno)})"
        if e.errno in (errno.EACCES, errno.EPERM):      # (root's or another user's, made without --allow-other: it works for them)
            return "healthy", "Another user's mount: not open to you"
        return "stale", f"OS error ({os.strerror(e.errno)})"


SYSTEMD_STATE_WORDS = ("active", "inactive", "failed", "activating", "deactivating", "reloading", "refreshing",
                       "maintenance", "unknown")


def active_conflicting_system_units(state: dict) -> list[str]:
    """Running system units that mount the same folder as a mount of yours. (Only those: any other rclone mount set up by
    hand was called "conflicting" too, and switched off or advised against.)"""
    out: list[str] = []
    folders = [m["mount_point"].rstrip("/") for m in state.get("mounts", [])
               if m.get("scope", "user") == "user" and m["mount_point"].rstrip("/")]
    for unit_file in sorted(SYSTEMD_SYSTEM_DIR.glob("*.service")) if folders and SYSTEMD_SYSTEM_DIR.exists() else []:
        try:
            content = unit_file.read_text(errors="replace")
        except OSError:
            continue
        if "rclone" in content and "mount" in content and any(
                re.search(r"(?<![\w./-])" + re.escape(f) + r"/?(?![\w./-])", content) for f in folders):
            if run_systemctl_system_status(unit_file.name) in ("active", "activating", "restarting"):
                out.append(unit_file.name)
    return out


def scan_stale_and_conflicting_mounts(state: dict) -> dict:
    """What's wrong with the rclone mounts. An issue's "auto" says whether the start-up fix may clear it by itself: never a
    system service's mount (it isn't ours, and nothing would mount it again), nor one whose service can't be asked or started."""
    active_fuse = get_fuse_rclone_mounts()
    fuse_by_target: dict[str, list[dict]] = {}
    for item in active_fuse:
        norm = item["mount_point"].rstrip("/") or "/"
        fuse_by_target.setdefault(norm, []).append(item)

    issues: list[dict] = []
    seen_targets: set[str] = set()

    units: list[tuple[str, str, str, str]] = []
    for m in state.get("mounts", []):
        mp = m["mount_point"].rstrip("/") or "/"
        svc = m.get("unit_name") or f"rclone-mount-{m['name']}.service"
        scope = m.get("scope", "user")
        unit_state = run_systemctl_user("is-active", svc)[1] if scope == "user" else run_systemctl_system_status(svc)
        units.append((mp, svc, scope, unit_state.split("\n")[0].strip()))
    running = {mp for mp, _svc, _scope, st in units if st == "active"}     # (two entries for one folder: one of them runs it)

    for mp, svc, scope, unit_state in units:
        seen_targets.add(mp)
        health, detail = check_mount_point_health(mp)
        mounted_entries = fuse_by_target.get(mp, [])
        # (no state at all — "Failed to connect to bus", as after `sudo -u` — isn't a failed service: the mount may be fine)
        auto = scope == "user" and unit_state in SYSTEMD_STATE_WORDS

        if health == "stale":
            issues.append({
                "mount_point": mp,
                "service": svc,
                "scope": scope,
                "category": "Stale FUSE Endpoint",
                "detail": detail,
                "restart_user_unit": scope == "user",
                "auto": auto,
            })
        elif len(mounted_entries) > 1:
            issues.append({
                "mount_point": mp,
                "service": svc,
                "scope": scope,
                "category": "Duplicate Stacked Mount",
                "detail": f"{len(mounted_entries)} stacked rclone mounts on same path",
                "restart_user_unit": scope == "user",
                "auto": auto,
            })
        elif len(mounted_entries) == 1 and unit_state in ("inactive", "failed") and mp not in running:
            issues.append({
                "mount_point": mp,
                "service": svc,
                "scope": scope,
                "category": "Blocking Mount (Service Failed)",
                "detail": f"Already mounted ({mounted_entries[0]['source']}) while {svc} is '{unit_state}'",
                "restart_user_unit": scope == "user",
                "auto": auto,
            })

    for mp, entries in fuse_by_target.items():
        if mp in seen_targets:
            continue
        health, detail = check_mount_point_health(mp)
        if health == "stale" or len(entries) > 1:
            issues.append({
                "mount_point": mp,
                "service": "(unmanaged mount)",
                "scope": "external",
                "category": "Stale Unmanaged FUSE Mount",
                "detail": detail if health == "stale" else f"{len(entries)} stacked mounts",
                "restart_user_unit": False,
            })

    return {
        "active_fuse": active_fuse,
        "issues": issues,
        "conflicting_system_units": active_conflicting_system_units(state),
    }


def unmount_path_lazy(mount_point: str) -> tuple[bool, str]:
    fusermount_bin = shutil.which("fusermount3") or shutil.which("fusermount")
    cmds: list[list[str]] = []
    if fusermount_bin:
        cmds.append([fusermount_bin, "-uz", mount_point])
    if shutil.which("umount"):
        cmds.append(["umount", "-l", mount_point])

    last_err = "No unmount binary found"
    for cmd in cmds:
        res = subprocess.run(cmd, capture_output=True, text=True)
        if res.returncode == 0:
            return True, f"Unmounted {mount_point} via {' '.join(cmd)}"
        last_err = (res.stderr or res.stdout).strip()
    return False, f"Failed to unmount {mount_point}: {last_err}"


def diagnose_mount_crash_history(state: dict) -> dict:
    causes: list[dict] = []
    evidence_lines: list[str] = []

    active_sys = active_conflicting_system_units(state)
    if active_sys:
        causes.append({
            "title": "Duplicate System-Level vs. User-Level Mount Units",
            "detail": f"Active system units ({', '.join(active_sys)}) already mounted the folders, causing user units to fail with 'directory already mounted'.",
            "prevention": "Disable the system-level units so only your user-level systemd units manage those paths.",
        })

    unit_args = []
    for m in state.get("mounts", []):
        svc = m.get("unit_name") or f"rclone-mount-{m['name']}.service"
        unit_args.extend(["-u", svc])

    journal_text = ""
    if unit_args:
        try:
            res = subprocess.run(
                ["journalctl", "--user", *unit_args, "-n", "250", "--no-pager", "-o", "short-iso"],
                capture_output=True,
                text=True,
            )
            journal_text = res.stdout
        except Exception:
            pass

    if "directory already mounted" in journal_text:
        causes.append({
            "title": "Orphaned Kernel Mount Entry Left After Restart/Crash",
            "detail": "Logs show 'Fatal error: directory already mounted'. When rclone exited while files were open or before ExecStartPre lazy-unmount existed, the kernel kept the mount point occupied.",
            "prevention": "Regenerate unit files via 'Edit & Optimize Selected' so ExecStartPre=-fusermount3 -uz clears dead endpoints automatically.",
        })

    if "Resource busy" in journal_text or "Transport endpoint is not connected" in journal_text:
        causes.append({
            "title": "Open File Handles During Service Stop ('Resource busy')",
            "detail": "A process (terminal shell, sync script, or app) held an open file handle inside the mount when rclone stopped, leaving a disconnected FUSE socket.",
            "prevention": "ExecStop=fusermount3 -uz detaches busy mounts lazily without hanging or poisoning the mount path.",
        })

    if any(k in journal_text for k in ("SIGKILL", "status=9/KILL", "out-of-memory", "oom-kill")):
        causes.append({
            "title": "Process Killed by SIGKILL / Linux OOM Killer",
            "detail": "rclone was abruptly terminated with SIGKILL (bypassing cleanup), often caused by high --buffer-size or --vfs-read-ahead during parallel scans.",
            "prevention": "Keep --buffer-size at 64M and ensure swap/RAM headroom is available.",
        })

    if any(k in journal_text for k in ("connection reset", "i/o timeout", "TLS handshake timeout", "502 Bad Gateway", "504 Gateway")):
        causes.append({
            "title": "Upstream Remote / Network Connection Dropouts",
            "detail": "Logs show network or HTTP gateway timeouts communicating with your remote server.",
            "prevention": "Restart=on-failure with ExecStartPre lazy-unmount automatically recovers from transient network drops.",
        })

    for line in journal_text.splitlines():
        if any(k in line for k in ("Fatal error", "ERROR", "Failed", "SIGKILL", "oom", "Resource busy", "Transport endpoint")):
            evidence_lines.append(line)

    try:
        dmesg_res = subprocess.run(["dmesg", "-T"], capture_output=True, text=True)
        if dmesg_res.returncode == 0:
            for line in dmesg_res.stdout.splitlines():
                if any(k in line.lower() for k in ("rclone", "oom-killer", "out of memory")):
                    evidence_lines.append(f"[dmesg] {line}")
    except Exception:
        pass

    return {
        "causes": causes,
        "evidence": evidence_lines[-12:],
    }


# --- ACTIVE SYNC JOB RC TELEMETRY & SAFE TERMINATION ---
def _format_elapsed(seconds: float) -> str:
    total = max(0, int(seconds))
    hrs, rem = divmod(total, 3600)
    mins, secs = divmod(rem, 60)
    if hrs > 0:
        return f"{hrs}h {mins:02d}m {secs:02d}s"
    return f"{mins}m {secs:02d}s"


def _format_bytes(num_bytes: float) -> str:
    for unit in ("B", "KB", "MB", "GB", "TB"):
        if abs(num_bytes) < 1024.0:
            return f"{num_bytes:.2f}{unit}"
        num_bytes /= 1024.0
    return f"{num_bytes:.2f}PB"


def _proc_uid(pid_dir: Path) -> int | None:
    try:
        return pid_dir.stat().st_uid
    except OSError:
        return None


def _rc_login(pid_dir: Path) -> tuple[str, str] | None:
    """The live-progress login a run made up for itself (in its environment — readable by its own user only)."""
    try:
        env = dict(x.split("=", 1) for x in (pid_dir / "environ").read_bytes().decode("utf-8", "replace").split("\0")
                   if "=" in x)
    except OSError:
        return None
    return (env["RCLONE_RC_USER"], env.get("RCLONE_RC_PASS", "")) if env.get("RCLONE_RC_USER") else None


def _query_rclone_rc_stats(rc_addr: str, login: tuple[str, str] | None = None) -> dict | None:
    if not rc_addr:
        return None
    url = f"http://{rc_addr}/core/stats"
    hdr = {"Content-Type": "application/json"}
    if login:
        import base64
        hdr["Authorization"] = "Basic " + base64.b64encode(f"{login[0]}:{login[1]}".encode()).decode()
    req = urllib.request.Request(url, data=b"{}", headers=hdr)
    try:
        with urllib.request.urlopen(req, timeout=0.35) as resp:
            if resp.status == 200:
                return json.loads(resp.read().decode("utf-8", errors="replace"))
    except Exception:
        return None
    return None


def get_active_sync_jobs() -> list[dict]:
    jobs: list[dict] = []
    proc_root = Path("/proc")
    if not proc_root.exists():
        return jobs

    try:
        boot_stat = Path("/proc/stat").read_text()
        btime_match = re.search(r"^btime\s+(\d+)", boot_stat, re.MULTILINE)
        boot_time = float(btime_match.group(1)) if btime_match else time.time()
        clk_tck = os.sysconf(os.sysconf_names["SC_CLK_TCK"])
    except Exception:
        boot_time = time.time()
        clk_tck = 100

    for entry in proc_root.iterdir():
        if not entry.name.isdecimal():
            continue
        pid = int(entry.name)
        try:
            cmdline_bytes = (entry / "cmdline").read_bytes()
            if not cmdline_bytes:
                continue
            args = [a.decode("utf-8", errors="replace") for a in cmdline_bytes.split(b"\x00") if a]
        except Exception:
            continue

        if len(args) < 4:
            continue
        exe_name = Path(args[0]).name
        if exe_name != "rclone":
            continue

        subcmd = next((tok for tok in args[1:3] if tok in ("sync", "bisync", "copy")), None)
        if not subcmd:
            continue

        try:
            sync_idx = args.index(subcmd)
        except ValueError:
            continue

        positionals: list[str] = []
        temp_log_file = ""
        rc_addr = ""
        skip_next_for = ""
        value_flags = {
            "--transfers", "--checkers", "--timeout", "--contimeout",
            "--retries", "--low-level-retries", "--exclude", "--include",
            "--filter", "--log-file", "--log-level", "--config",
            "--bwlimit", "--tpslimit", "--backup-dir", "--max-delete",
            "--rc-addr", "--rc-user", "--rc-pass", "--conflict-resolve",
            "--conflict-loser", "--workdir",
        }
        for tok in args[sync_idx + 1:]:
            if skip_next_for:
                if skip_next_for == "--log-file":
                    temp_log_file = tok
                elif skip_next_for == "--rc-addr":
                    rc_addr = tok
                skip_next_for = ""
                continue
            if tok.startswith("--log-file="):
                temp_log_file = tok.split("=", 1)[1]
                continue
            if tok.startswith("--rc-addr="):
                rc_addr = tok.split("=", 1)[1]
                continue
            if tok in ("--log-file", "--rc-addr"):
                skip_next_for = tok
                continue
            if tok.startswith("-"):
                if "=" not in tok and tok in value_flags:
                    skip_next_for = tok
                continue
            positionals.append(tok)

        if len(positionals) < 2:
            continue

        source, dest = positionals[0], positionals[1]

        elapsed_str = "-"
        try:
            stat_text = (entry / "stat").read_text()
            after_comm = stat_text.rsplit(")", 1)[1].split()
            starttime_ticks = float(after_comm[19])
            start_epoch = boot_time + (starttime_ticks / clk_tck)
            elapsed_str = _format_elapsed(time.time() - start_epoch)
        except Exception:
            pass

        progress_str = "Scanning..."
        pct_val = None
        speed_str = "-"
        eta_str = "-"
        latest_activity = f"[{subcmd}] Checking files..."
        if "--dry-run" in args:      # (a new mirror's preview before it's saved: it changes nothing)
            latest_activity = "👁 preview (dry run) — nothing is changed: a new sync is checked before it's saved"

        rc_stats = _query_rclone_rc_stats(rc_addr, _rc_login(entry))
        if rc_stats:
            done_bytes = float(rc_stats.get("bytes") or 0)
            total_bytes = float(rc_stats.get("totalBytes") or 0)
            speed_bps = float(rc_stats.get("speed") or 0)
            eta_sec = rc_stats.get("eta")
            transfers_done = int(rc_stats.get("transfers") or 0)
            total_transfers = int(rc_stats.get("totalTransfers") or 0)

            if total_bytes > 0:
                pct = pct_val = min(100.0, (done_bytes / total_bytes) * 100.0)
                progress_str = f"{pct:5.1f}% ({_format_bytes(done_bytes)}/{_format_bytes(total_bytes)})"
            elif total_transfers > 0:
                pct = pct_val = min(100.0, (transfers_done / total_transfers) * 100.0)
                progress_str = f"{pct:5.1f}% ({transfers_done}/{total_transfers} files)"
            else:
                progress_str = f"0.0% ({_format_bytes(done_bytes)})"

            if speed_bps > 0:
                speed_str = f"{speed_bps / (1024 * 1024):.2f} MB/s"
            else:
                speed_str = "0.00 MB/s"

            if isinstance(eta_sec, (int, float)) and eta_sec >= 0:
                eta_str = _format_elapsed(float(eta_sec))
            else:
                eta_str = "Calculating..."

            active_transfers = rc_stats.get("transferring") or []
            if active_transfers:
                first = active_transfers[0]
                fname = Path(first.get("name", "")).name
                fpct = first.get("percentage", 0)
                extra = f" (+{len(active_transfers) - 1} more)" if len(active_transfers) > 1 else ""
                latest_activity = f"[{subcmd} {fpct}%] {fname}{extra}"
            elif int(rc_stats.get("checks") or 0) > 0:
                latest_activity = f"[{subcmd}] Checked {rc_stats.get('checks')} / {rc_stats.get('totalChecks', '?')} files"
        elif temp_log_file and Path(temp_log_file).exists():
            try:
                lines = Path(temp_log_file).read_text(errors="replace").splitlines()
                for line in reversed(lines[-15:]):
                    clean = line.strip()
                    if clean:
                        latest_activity = f"[{subcmd}] {clean[-52:]}"
                        break
            except Exception:
                pass

        pair_hash = hashlib.md5(f"{source}|{dest}".encode("utf-8")).hexdigest()
        lock_file = LOCK_DIR / f"sync_{pair_hash}.lock"

        jobs.append({
            "pid": pid,
            "subcmd": subcmd,
            "source": source,
            "dest": dest,
            "elapsed": elapsed_str,
            "progress": progress_str,
            "pct": pct_val,
            "rc_ok": bool(rc_stats),
            "uid": _proc_uid(entry),
            "speed": speed_str,
            "eta": eta_str,
            "activity": latest_activity,
            "rc_addr": rc_addr,
            "lock_file": str(lock_file) if lock_file.exists() else "",
            "temp_log": temp_log_file,
        })

    return jobs


async def safely_terminate_sync_job(job: dict, timeout: float = 10.0) -> tuple[bool, str]:
    pid = job["pid"]
    lock_path = Path(job["lock_file"]) if job.get("lock_file") else None

    def _pid_alive(target_pid: int) -> bool:
        try:
            os.kill(target_pid, 0)
            return True
        except ProcessLookupError:
            return False
        except PermissionError:
            return True

    if not _pid_alive(pid):
        if lock_path and lock_path.exists():
            lock_path.unlink(missing_ok=True)
        return True, f"PID {pid} had already finished."

    try:
        os.kill(pid, signal.SIGINT)
    except ProcessLookupError:
        return True, f"PID {pid} exited cleanly."
    except PermissionError as e:
        return False, f"Permission denied signaling PID {pid}: {e}"

    deadline = time.monotonic() + (timeout * 0.6)
    while time.monotonic() < deadline:
        if not _pid_alive(pid):
            if lock_path and lock_path.exists():
                lock_path.unlink(missing_ok=True)
            return True, f"PID {pid} stopped gracefully via SIGINT (partial files cleaned)."
        await asyncio.sleep(0.25)

    try:
        os.kill(pid, signal.SIGTERM)
    except ProcessLookupError:
        if lock_path and lock_path.exists():
            lock_path.unlink(missing_ok=True)
        return True, f"PID {pid} stopped cleanly."

    deadline2 = time.monotonic() + (timeout * 0.4)
    while time.monotonic() < deadline2:
        if not _pid_alive(pid):
            if lock_path and lock_path.exists():
                lock_path.unlink(missing_ok=True)
            return True, f"PID {pid} terminated via SIGTERM."
        await asyncio.sleep(0.25)

    return False, f"PID {pid} is still shutting down (waiting on remote I/O)."


# --- SERVICE & SCRIPT PARSERS / AUDITORS ---
def _unfold_unit_lines(text: str) -> dict[str, list[str]]:
    unfolded = re.sub(r"\\\s*\n\s*", " ", text)
    directives: dict[str, list[str]] = {}
    for raw_line in unfolded.splitlines():
        line = raw_line.strip()
        if not line or line.startswith(("#", ";", "[")):
            continue
        if "=" in line:
            k, v = line.split("=", 1)
            directives.setdefault(k.strip(), []).append(v.strip())
    return directives


def _extract_flag_value(tokens: list[str], flag: str) -> str | None:
    for i, tok in enumerate(tokens):
        if tok == flag and i + 1 < len(tokens):
            return tokens[i + 1]
        if tok.startswith(flag + "="):
            return tok.split("=", 1)[1]
    return None


# rclone's switches that take no value (of `rclone mount --help` and `rclone help flags`; what isn't here is read from what follows it)
RCLONE_SWITCHES = frozenset("--" + x for x in (
    "allow-idmap allow-non-empty allow-other allow-root ask-password async-read auto-confirm daemon debug-fuse default-permissions "
    "direct-io disable-http-keep-alives disable-http2 dump-bodies dump-headers fast-list human-readable ignore-case ignore-checksum "
    "ignore-size links log-systemd metadata network-mode no-check-certificate no-checksum no-console no-gzip-encoding no-modtime "
    "no-seek no-unicode-normalization noappledouble noapplexattr quiet rc rc-enable-metrics rc-no-auth rc-serve read-only "
    "stats-one-line syslog use-cookies use-json-log use-mmap use-server-modtime verbose vfs-block-norm-dupes vfs-case-insensitive "
    "vfs-fast-fingerprint vfs-links vfs-refresh vfs-used-is-size write-back-cache").split())
# the ones the app has a box for, or writes itself
MOUNT_FORM_FLAGS = {"--vfs-cache-mode", "--vfs-cache-max-size", "--vfs-read-ahead", "--vfs-cache-max-age", "--dir-cache-time",
                    "--poll-interval", "--buffer-size", "--transfers", "--vfs-read-chunk-size", "--vfs-read-chunk-size-limit",
                    "--attr-timeout"}
MOUNT_OWN_FLAGS = {"--vfs-cache-poll-interval": "5m", "--multi-thread-streams": "8"}
# never carried over: systemd starts and watches the mount itself, and these do nothing on a mount, or ask a question nobody sees
MOUNT_DROPPED_FLAGS = {"--daemon", "--daemon-wait", "--daemon-timeout", "--fast-list", "--ask-password"}


def mount_cmd_parts(tokens: list[str]) -> tuple[list[str], list[tuple[str, str | None]]]:
    """What comes after "rclone" in a mount command: (remote and folder, [(flag, its value or None)])."""
    def read(unknown_takes_value: bool) -> tuple[list[str], list[tuple[str, str | None]]]:
        pos: list[str] = []
        flags: list[tuple[str, str | None]] = []
        i = 0
        while i < len(tokens):
            tok = tokens[i]
            i += 1
            if not tok.startswith("-") or tok == "-":
                if tok != "mount" or pos:
                    pos.append(tok)
                continue
            if "=" in tok and tok.startswith("--"):
                flags.append((tok.split("=", 1)[0], tok.split("=", 1)[1]))
                continue
            nxt, after = (tokens[i:i + 2] + [None, None])[:2]
            known = tok in MOUNT_FORM_FLAGS or tok in MOUNT_OWN_FLAGS or tok == "-o"
            takes = nxt is not None and tok not in RCLONE_SWITCHES and (tok.startswith("--") or tok == "-o") and (known or (
                unknown_takes_value and not nxt.startswith("--") and
                # ("--some-switch gdrive: /mnt/x": what follows is the mount itself)
                not (re.match(r"^[^/:=]+:", nxt) and after is not None and after.startswith(("/", "%", "$", "~")))))
            flags.append((tok, nxt if takes else None))
            i += takes
        return pos, flags
    parts = read(True)
    if len(parts[0]) < 2 and len(read(False)[0]) == 2:
        parts = read(False)
    return parts


def mount_extra_flags(flags: list[tuple[str, str | None]]) -> list[str]:
    """The flags of a mount the app has no box for, as they stand in the unit (one "--flag=value" each)."""
    out = []
    for k, v in flags:
        if k in MOUNT_FORM_FLAGS or k in MOUNT_DROPPED_FLAGS or MOUNT_OWN_FLAGS.get(k, "") == v or \
                (k == "--password-command" and RCLONE_PASS_FILE.name in (v or "")) or \
                (k == "--config" and v == str(rclone_config_path())):
            continue
        out.append(k if v is None else f"{k}={v}" if k.startswith("--") else f"{k}{v}")
    return out


def rclone_flag_secret(flag: str) -> bool:
    """Does this "--flag=value" hold a password or key itself?"""
    name = flag.split("=", 1)[0]
    return bool(re.search(r"pass|secret|token|-key$|key-pem|credentials$|sas-url|connection-string|^--header", name)) and \
        not name.endswith(("-command", "-file"))


def _unit_rclone_cmd(unit_path: Path) -> tuple[dict[str, list[str]], list[str]] | None:
    """(directives, the words after "rclone") of a unit that runs `rclone mount`, else None."""
    try:
        directives = _unfold_unit_lines(unit_path.read_text(errors="replace"))
    except OSError:
        return None
    cmd = next((c for c in directives.get("ExecStart", []) if "rclone" in c and "mount" in c), None)
    if not cmd:
        return None
    try:
        tokens = shlex.split(cmd)
    except ValueError:
        tokens = cmd.split()
    at = next((i for i, x in enumerate(tokens) if os.path.basename(x.lstrip("-@:+!")) == "rclone"), None)
    if at is None and "mount" in tokens:      # (a program of another name, "rclone-beta": what's before "mount" isn't the remote)
        at = tokens.index("mount") - 1
    tokens = tokens[at + 1:] if at is not None else []
    return (directives, tokens) if "mount" in tokens else None


def mount_unit_path(m: dict) -> Path:
    unit = m.get("unit_name") or f"rclone-mount-{safe_unit_slug(m.get('name', ''))}.service"
    return Path(m.get("unit_path") or (SYSTEMD_SYSTEM_DIR if m.get("scope") == "system" else SYSTEMD_USER_DIR) / unit)


def mount_file_ours(p: Path) -> bool | None:
    """Did the app write this mount unit? None: there's no such file. One that can't be read isn't ours to replace."""
    try:
        return "Description=Rclone Mount (" in p.read_text(errors="replace")
    except FileNotFoundError:
        return None
    except OSError:
        return False


def mount_unit_ours(m: dict) -> bool | None:
    """Is this mount's unit one the app named AND wrote? Only those are ever written again by themselves: a unit you made by hand, or
    named yourself, keeps your own flags and stays the only one. None: ours by name, but the file isn't there."""
    if m.get("scope", "user") != "user" or \
            (m.get("unit_name") and m["unit_name"] != f"rclone-mount-{safe_unit_slug(m.get('name', ''))}.service"):
        return False
    return mount_file_ours(mount_unit_path(m))


def mount_with_own_flags(m: dict) -> dict:
    """The mount with the flags its unit has now that the app has no box for ("extra_args"): one added by hand since the last look
    isn't lost when the unit is written again."""
    got = _unit_rclone_cmd(mount_unit_path(m))
    return {**m, "extra_args": mount_extra_flags(mount_cmd_parts(got[1])[1])} if got else m


def mount_unit_left_out(m: dict) -> list[str]:
    """What a unit you made yourself has that the app's own unit won't (shown before it's replaced)."""
    got = _unit_rclone_cmd(mount_unit_path(m))
    if not got or mount_unit_ours(m):
        return []
    directives, tokens = got
    out = [k if v is None else f"{k}={v}" for k, v in mount_cmd_parts(tokens)[1] if k in MOUNT_DROPPED_FLAGS]
    for key, vals in directives.items():
        for v in vals:
            if key in ("Description", "Documentation", "Type", "ExecStart", "Wants", "Restart", "RestartSec") or \
                    (key == "After" and v == "network-online.target") or (key == "WantedBy" and v == "default.target") or \
                    (key in ("ExecStartPre", "ExecStop") and re.search(r"fusermount|umount|mkdir", v)) or \
                    (key == "Environment" and v.strip('"') == f"RCLONE_CONFIG={rclone_config_path()}"):
                continue
            if key == "Environment":      # (a password in one isn't shown)
                v = re.sub(r"(\w*(?:PASS|SECRET|TOKEN|KEY)\w*=).*", r"\1…", v, flags=re.I)
            out.append(f"{key}={v}")
    return out


def rewrite_mount(state: dict, i: int, upd: dict, why: str, report: list[str]) -> None:
    """Put a mount's changed settings in place (a renamed remote, a moved folder): its unit written again and restarted. A unit that isn't
    the app's is left as it is, its entry too, and named."""
    m = state["mounts"][i]
    if mount_unit_ours(m) is False:
        report.append(f"⚠️ rclone mount {m.get('name')}: {why}, but its service {mount_unit_path(m)} isn't one backupmanager made, so it "
                      "wasn't changed. Change it there by hand, then restart it")
        return
    try:
        unit = generate_mount_service(upd)
        state["mounts"][i] = upd
        run_systemctl_user("daemon-reload")
        if upd.get("enable", True):
            ok, out = run_systemctl_user("restart", unit.name)
            if not ok:
                report.append(f"❌ rclone mount {upd['name']}: {upd.get('remote')} at {upd.get('mount_point')}, unit rewritten, but it didn't "
                              f"restart: {str(out).strip()[-300:]}")
                return
        report.append(f"✅ rclone mount {upd['name']}: {upd.get('remote')} at {upd.get('mount_point')}, unit rewritten"
                      + (" and restarted" if upd.get("enable", True) else ""))
    except Exception as e:  # noqa: BLE001
        report.append(f"❌ rclone mount {m.get('name')}: {e}")


def parse_mount_unit_file(unit_path: Path, scope: str = "user") -> dict | None:
    got = _unit_rclone_cmd(unit_path)
    if not got:
        return None
    directives, tokens = got
    positionals, flags = mount_cmd_parts(tokens)
    if len(positionals) < 2:
        return None

    # (systemd's own escapes undone: %% → %, $$ → $ — read back as written, never escaped again at the next write)
    # (%h is your home folder: written back as "%%h" it became a folder called %h)
    remote, mount_point = (re.sub(r"%([%h])", lambda m: "%" if m[1] == "%" else str(HOME) if scope == "user" else m[0], x)
                           .replace("$$", "$") for x in positionals[:2])
    unit_filename = unit_path.name
    slug = re.sub(r"^rclone-mount-", "", unit_filename)
    slug = re.sub(r"\.service$", "", slug)

    vfs_mode = _extract_flag_value(tokens, "--vfs-cache-mode") or "off"
    cache_size = _extract_flag_value(tokens, "--vfs-cache-max-size") or "10G"
    cache_age = _extract_flag_value(tokens, "--vfs-cache-max-age") or "48h"
    dir_cache = _extract_flag_value(tokens, "--dir-cache-time") or "60s"
    poll_interval = _extract_flag_value(tokens, "--poll-interval") or "30s"
    buffer_size = _extract_flag_value(tokens, "--buffer-size") or "64M"
    read_ahead = _extract_flag_value(tokens, "--vfs-read-ahead") or "128M"
    transfers = _extract_flag_value(tokens, "--transfers") or "8"
    read_chunk = _extract_flag_value(tokens, "--vfs-read-chunk-size") or ""
    read_chunk_limit = _extract_flag_value(tokens, "--vfs-read-chunk-size-limit") or ""
    attr_timeout = _extract_flag_value(tokens, "--attr-timeout") or ""
    has_fast_list = any(k == "--fast-list" for k, _v in flags)
    unit_type = (directives.get("Type") or ["simple"])[-1]
    exec_stops = directives.get("ExecStop", [])
    exec_pres = directives.get("ExecStartPre", [])
    has_lazy_unmount = any("fusermount" in s and "-u" in s for s in exec_stops)
    has_pre_unmount = any("fusermount" in s and "-u" in s for s in exec_pres)
    has_mkdir_pre = any("mkdir" in s for s in exec_pres)
    restart_policy = (directives.get("Restart") or ["no"])[-1]

    return {
        "name": slug,
        "unit_name": unit_filename,
        "unit_path": str(unit_path),
        "scope": scope,
        "remote": remote,
        "mount_point": mount_point,
        "vfs_cache_mode": vfs_mode,
        "cache_size": cache_size,
        "cache_age": cache_age,
        "dir_cache_time": dir_cache,
        "poll_interval": poll_interval,
        "buffer_size": buffer_size,
        "read_ahead": read_ahead,
        "transfers": transfers,
        "read_chunk_size": read_chunk,
        "read_chunk_limit": read_chunk_limit,
        "attr_timeout": attr_timeout,
        "fast_list": has_fast_list,
        "unit_type": unit_type,
        "has_lazy_unmount": has_lazy_unmount,
        "has_pre_unmount": has_pre_unmount,
        "has_mkdir_pre": has_mkdir_pre,
        "restart_policy": restart_policy,
        "extra_args": mount_extra_flags(flags),
    }


def audit_mount_config(mount: dict) -> list[dict]:
    findings: list[dict] = []

    if mount.get("vfs_cache_mode", "off") != "full":
        findings.append({
            "severity": "HIGH",
            "issue": f"--vfs-cache-mode is '{mount.get('vfs_cache_mode', 'off')}' (breaks random writes/renames/app locks).",
            "fix": "Set --vfs-cache-mode full for full POSIX read/write compatibility.",
        })

    if mount.get("unit_type") != "notify":
        findings.append({
            "severity": "HIGH",
            "issue": f"Systemd Type={mount.get('unit_type', 'simple')} reports active before FUSE mount is ready.",
            "fix": "Set Type=notify so dependent services wait until rclone finishes mounting.",
        })

    if not mount.get("has_lazy_unmount"):
        findings.append({
            "severity": "HIGH",
            "issue": "Missing ExecStop lazy unmount (fusermount3 -uz); restarts can leave stale FUSE endpoints.",
            "fix": "Add ExecStop=fusermount3 -uz \"<mount_point>\".",
        })

    if not mount.get("has_pre_unmount"):
        findings.append({
            "severity": "MED",
            "issue": "Missing ExecStartPre=-fusermount3 -uz cleanup (can fail with 'directory already mounted' after crash).",
            "fix": "Add ExecStartPre=-fusermount3 -uz \"<mount_point>\" before mounting.",
        })

    if not mount.get("has_mkdir_pre"):
        findings.append({
            "severity": "MED",
            "issue": "Missing ExecStartPre=/bin/mkdir -p; service fails if mount directory is missing.",
            "fix": "Add ExecStartPre=/bin/mkdir -p \"<mount_point>\".",
        })

    if mount.get("restart_policy") in ("no", "", None):
        findings.append({
            "severity": "MED",
            "issue": "No Restart=on-failure policy configured.",
            "fix": "Add Restart=on-failure and RestartSec=5.",
        })

    if mount.get("fast_list"):
        findings.append({
            "severity": "LOW",
            "issue": "--fast-list is present on mount command (rclone ignores --fast-list on mounts and logs a NOTICE).",
            "fix": "Remove --fast-list from rclone mount service.",
        })

    if (not mount.get("buffer_size") or mount.get("buffer_size") in ("16M", "0")) \
            and mount.get("preset") != "small":  # the small-files preset uses 16M on purpose
        findings.append({
            "severity": "LOW",
            "issue": f"Default/small --buffer-size ({mount.get('buffer_size', '16M')}) limits streaming throughput.",
            "fix": "Increase --buffer-size to 64M and --vfs-read-ahead to 128M.",
        })

    if mount.get("scope") == "system":
        findings.append({
            "severity": "INFO",
            "issue": f"System-level unit ({mount.get('unit_path')}) requires root to overwrite directly.",
            "fix": "Saving here will create/manage a user-level unit.",
        })

    return findings


def _bash_undq(value: str) -> str:
    """Reverse _bash_dq (values written into the script are backslash-escaped)."""
    return re.sub(r"\\(.)", r"\1", value)


def parse_existing_sync_script(script_path: Path) -> dict | None:
    if not script_path.exists():
        return None
    try:
        text = script_path.read_text(errors="replace")
    except Exception:
        return None

    parsed: dict = {"syncs": []}

    wh = re.search(r'^DISCORD_WEBHOOK="((?:[^"\\]|\\.)*)"', text, re.MULTILINE)
    if wh and _bash_undq(wh.group(1)).startswith("https://"):
        parsed["discord_webhook"] = _bash_undq(wh.group(1))

    for key, var in (
        ("settle_seconds", "SETTLE_SECONDS"),
        ("max_wait_seconds", "MAX_WAIT_SECONDS"),
        ("max_concurrent_jobs", "MAX_CONCURRENT_JOBS"),
        ("bisync_poll_seconds", "BISYNC_POLL_SECONDS"),
    ):
        m = re.search(rf"^{var}=(\d+)", text, re.MULTILINE)
        if m:
            parsed[key] = int(m.group(1))

    # (the list ends at a line that's only ")" — as the old app wrote it; a folder like "Photos (2024)" has one inside a line)
    arr_match = (re.search(r"SYNC_MAPPINGS=\((.*?)^[ \t]*\)[ \t]*$", text, re.DOTALL | re.MULTILINE)
                 or re.search(r"SYNC_MAPPINGS=\((.*?)\)", text, re.DOTALL))
    if arr_match:
        block = arr_match.group(1)
        pending_label = ""
        for raw_line in block.splitlines():
            line = raw_line.strip()
            if not line:
                continue
            if line.startswith("#"):
                pending_label = line.lstrip("#").strip()
                continue
            field = r'((?:[^"\\|]|\\.)+)'  # escape-aware (values are _bash_dq-escaped)
            m3 = re.match(rf'^"{field}\|{field}\|([^"]+)"$', line)
            if m3:
                mode_val = m3.group(3).strip().lower()
                if mode_val not in ("oneway", "bisync", "copy"):
                    mode_val = "oneway"
                parsed["syncs"].append({
                    "label": pending_label,
                    "source": _bash_undq(m3.group(1).strip()),
                    "dest": _bash_undq(m3.group(2).strip()),
                    "mode": mode_val,
                })
                pending_label = ""
                continue
            m2 = re.match(rf'^"{field}\|{field}"$', line)
            if m2:
                parsed["syncs"].append({
                    "label": pending_label,
                    "source": _bash_undq(m2.group(1).strip()),
                    "dest": _bash_undq(m2.group(2).strip()),
                    "mode": "oneway",
                })
                pending_label = ""

    return parsed


def scan_existing_services(state: dict) -> dict:
    found_mounts: list[dict] = []
    found_sync_units: list[dict] = []

    search_dirs = [(SYSTEMD_USER_DIR, "user"), (SYSTEMD_SYSTEM_DIR, "system")]
    for directory, scope in search_dirs:
        if not directory.exists():
            continue
        for unit_file in sorted(directory.glob("*.service")):
            if str(unit_file) in state.get("ignored_mount_units", []):
                continue        # the user removed it from the list and chose to leave the service alone
            try:
                content = unit_file.read_text(errors="replace")
            except Exception:
                continue

            if "rclone" in content and "mount" in content:
                parsed_mount = parse_mount_unit_file(unit_file, scope=scope)
                if parsed_mount:
                    found_mounts.append(parsed_mount)
            elif (
                "rclone-sync" in unit_file.name
                or "rclone-sync.sh" in content
                or ("rclone" in content and "sync" in content)
            ):
                directives = _unfold_unit_lines(content)
                exec_start = (directives.get("ExecStart") or [""])[-1]
                found_sync_units.append({
                    "unit_name": unit_file.name,
                    "unit_path": str(unit_file),
                    "scope": scope,
                    "exec_start": exec_start,
                    "kill_mode": (directives.get("KillMode") or ["mixed"])[-1],
                    "restart": (directives.get("Restart") or ["no"])[-1],
                    "has_lock_cleanup": any("rclone-sync-locks" in x for x in directives.get("ExecStartPre", [])),
                })

    existing_by_name = {m["name"]: m for m in state.get("mounts", [])}
    new_mounts_added = 0
    for fm in found_mounts:
        # (your own service of that name — in the list, or just found — stays: the system one you took it over from, its file still
        # there, replaced it at every start, and the healthy mount was then "blocking" and taken down. Only while your service's own
        # file is there: without it the system one is the one that mounts the folder, and it's the one to show)
        mine = existing_by_name.get(fm["name"])
        if fm.get("scope") == "system" and mine and mine.get("scope", "user") == "user" and \
                (SYSTEMD_USER_DIR / (mine.get("unit_name") or f"rclone-mount-{mine['name']}.service")).exists():
            continue
        if fm["name"] in existing_by_name:
            existing_by_name[fm["name"]] = {**existing_by_name[fm["name"]], **fm}
        else:
            existing_by_name[fm["name"]] = fm
            new_mounts_added += 1

    state["mounts"] = list(existing_by_name.values())
    state["discovered_sync_units"] = found_sync_units

    candidate_scripts = [SYNC_SCRIPT_PATH]
    for su in found_sync_units:
        exe = su["exec_start"].split()[0] if su["exec_start"] else ""
        if exe.endswith(".sh") and Path(exe).exists():
            p = Path(exe)
            if p not in candidate_scripts:
                candidate_scripts.append(p)

    new_syncs_added = 0
    existing_pairs = {(s["source"], s["dest"]) for s in state.get("syncs", [])}
    for sp in candidate_scripts:
        parsed_script = parse_existing_sync_script(sp)
        if not parsed_script:
            continue
        if not discord_channels(state) and parsed_script.get("discord_webhook"):
            save_channel(state, "main", parsed_script["discord_webhook"])
        for k in ("settle_seconds", "max_wait_seconds", "max_concurrent_jobs", "bisync_poll_seconds"):
            if k in parsed_script and state.get(k) == DEFAULT_STATE[k]:
                state[k] = parsed_script[k]
        for pair in parsed_script.get("syncs", []):
            key = (pair["source"], pair["dest"])
            if key not in existing_pairs:
                state["syncs"].append(pair)
                existing_pairs.add(key)
                new_syncs_added += 1

    normalize_sync_jobs(state)
    save_state(state)
    return {
        "total_mounts": len(state["mounts"]),
        "new_mounts": new_mounts_added,
        "total_syncs": len(state["syncs"]),
        "new_syncs": new_syncs_added,
        "sync_units": found_sync_units,
    }


def audit_sync_setup(state: dict) -> list[dict]:
    findings: list[dict] = []
    jobs = state.get("syncs", [])
    ours = {sync_unit_name(j) for j in jobs}

    for su in state.get("discovered_sync_units", []):
        if su["unit_name"] in ours:
            continue
        if su["unit_name"] == "rclone-sync.service":
            findings.append({
                "severity": "MED",
                "issue": "The old combined rclone-sync.service is still installed.",
                "fix": "Apply fixes: it's replaced by one script (and service, if real-time) per sync job.",
            })
            continue
        if su.get("kill_mode") != "control-group":
            findings.append({
                "severity": "MED",
                "issue": f"{su['unit_name']} (not managed here): KillMode is '{su.get('kill_mode')}' "
                         "(rclone child processes can survive a stop/restart).",
                "fix": "Set KillMode=control-group and TimeoutStopSec=30 in that unit.",
            })

    for j in jobs:
        name = j.get("label") or j["id"]
        script = Path(j.get("script_path") or sync_script_path(state, j))
        if j.get("trigger") != "cron-root" and not script.exists():
            findings.append({"severity": "HIGH", "issue": f"{name}: its script {script} is missing.",
                             "fix": "Apply fixes to regenerate it."})
        trig = "manual" if j.get("paused") else j.get("trigger")     # (⏸ paused: no watcher / cron line on purpose)
        if trig == "realtime":
            _, active = run_systemctl_user("is-active", sync_unit_name(j))
            if active != "active":
                findings.append({"severity": "HIGH",
                                 "issue": f"{name}: real-time service {sync_unit_name(j)} is {active or 'not installed'}.",
                                 "fix": "Apply fixes to reinstall and start it (check Live Logs if it keeps failing)."})
        elif trig in ("cron-user", "cron-root") and sync_scheduler(j) == "timer":
            if trig == "cron-root":
                _, en = _run_quiet(["systemctl", "is-enabled", sync_timer_paths(j)[1].name], timeout=10)
            else:
                _, en = run_systemctl_user("is-enabled", sync_timer_paths(j)[1].name)
            if en.strip() != "enabled":
                findings.append({"severity": "HIGH", "issue": f"{name}: its timer {sync_timer_paths(j)[1].name} is "
                                 f"{en.strip() or 'missing'}.", "fix": "Apply fixes to set it up again."})
        elif trig == "cron-user" and cron_entry_present(j["id"]) is False:
            findings.append({"severity": "HIGH", "issue": f"{name}: its entry in your crontab is missing.",
                             "fix": "Apply fixes to add it back."})
        for side, loc in [("Path 1", j["source"])] + [("Path 2", d) for d in sync_dests(j)]:
            if is_rclone_remote(loc):
                continue
            mst = marker_status(loc)
            if mst["state"] == "missing":
                findings.append({"severity": "HIGH",
                                 "issue": f"{name}: no .sync marker in {side} ({loc}), so the job is skipped.",
                                 "fix": "Create the missing .sync markers (remote sides are checked in the table)."})
            elif mst["state"] in ("lost", "replaced"):
                findings.append({"severity": "HIGH",
                                 "issue": f"{name}: {side} ({loc}): {marker_problem_text(mst)}, so the job is skipped.",
                                 "fix": "Check the drive/mount is connected, then use 🛟 Lost .sync Markers… "
                                        "(Create Missing Markers won't touch it)."})
        problem = sync_loop_problem(j["source"], sync_dests(j), state.get("mounts", []))
        if problem:
            findings.append({"severity": "HIGH", "issue": f"{name}: {problem}",
                             "fix": "Edit the job so neither side is inside a mount of the other side."})
    if any(sync_on_cron(j) and not j.get("paused") for j in jobs) and shutil.which("crontab") \
            and not cron_daemon_running():
        findings.append({"severity": "HIGH", "issue": "Scheduled sync jobs exist, but no cron daemon is running.",
                         "fix": "Start it: sudo systemctl enable --now cron (Debian/Ubuntu) or crond (Fedora/Arch)."})

    if not default_channel(state):
        findings.append({
            "severity": "LOW",
            "issue": "No universal Discord webhook (sync errors & missing-drive alerts won't notify you).",
            "fix": "Add one under 🔔 Notifications › 💬 Discord Webhooks.",
        })

    if state.get("settle_seconds", 30) < 10:
        findings.append({
            "severity": "LOW",
            "issue": f"Settle delay is very short ({state.get('settle_seconds')}s), which can trigger redundant syncs during multi-file writes.",
            "fix": "Use 20–30s settle_seconds with a 300s max_wait cap.",
        })

    return findings


# --- RCLONE MOUNT PERFORMANCE PRESETS ---
# Read chunk size = how much rclone asks the remote for per request (it doubles up to the limit
# while a file is read sequentially). Big chunks suit streaming big files; small chunks stop rclone
# downloading far more than a small file needs. Read-ahead / buffer = how far ahead it reads.
MOUNT_TUNABLES: list[str] = [
    "vfs_cache_mode", "cache_size", "cache_age", "dir_cache_time", "poll_interval", "buffer_size",
    "read_ahead", "read_chunk_size", "read_chunk_limit", "transfers", "attr_timeout",
]
MOUNT_PRESETS: dict[str, dict] = {
    "media": {
        "label": "🎬 Large media library — movies & TV (multi-GB files, streaming)",
        "desc": "Big read-ahead and chunks for smooth playback and seeking, a large week-long cache so "
                "re-watched files come from disk, and a 12h folder cache (libraries change rarely; "
                "remotes that support change polling still show new files within a minute).",
        "cache_gb": 100,
        "values": {"vfs_cache_mode": "full", "cache_age": "168h", "dir_cache_time": "12h", "poll_interval": "1m",
                   "buffer_size": "64M", "read_ahead": "512M", "read_chunk_size": "64M",
                   "read_chunk_limit": "2G", "transfers": "4", "attr_timeout": "10s"},
    },
    "music": {
        "label": "🎵 Music & photo library (1–50 MB files)",
        "desc": "Medium chunks and read-ahead: a whole song or photo arrives in one or two requests "
                "without over-fetching. 3-day cache, 1h folder cache.",
        "cache_gb": 30,
        "values": {"vfs_cache_mode": "full", "cache_age": "72h", "dir_cache_time": "1h", "poll_interval": "1m",
                   "buffer_size": "32M", "read_ahead": "128M", "read_chunk_size": "32M",
                   "read_chunk_limit": "512M", "transfers": "8", "attr_timeout": "5s"},
    },
    "general": {
        "label": "📄 Documents & general use (mixed sizes, read & write)",
        "desc": "Balanced defaults for everyday files that you also edit: changes made elsewhere show "
                "up within minutes, uploads go 8 at a time.",
        "cache_gb": 10,
        "values": {"vfs_cache_mode": "full", "cache_age": "48h", "dir_cache_time": "5m", "poll_interval": "30s",
                   "buffer_size": "32M", "read_ahead": "64M", "read_chunk_size": "16M",
                   "read_chunk_limit": "256M", "transfers": "8", "attr_timeout": "1s"},
    },
    "small": {
        "label": "🗂️ Many small files (code, notes, configs, thumbnails)",
        "desc": "Small chunks and little read-ahead so opening a tiny file doesn't download megabytes, "
                "16 parallel uploads for lots of small writes, and short folder caching so "
                "changes from other devices appear quickly.",
        "cache_gb": 5,
        "values": {"vfs_cache_mode": "full", "cache_age": "24h", "dir_cache_time": "1m", "poll_interval": "15s",
                   "buffer_size": "16M", "read_ahead": "16M", "read_chunk_size": "4M",
                   "read_chunk_limit": "64M", "transfers": "16", "attr_timeout": "1s"},
    },
}
MOUNT_CUSTOM = "custom"
RCLONE_MOUNT_FLAG_DEFAULTS = {"read_chunk_size": "128M", "read_chunk_limit": "off", "attr_timeout": "1s"}
VFS_CACHE_MODES = [
    ("full — reads & writes cached; works with every app (recommended)", "full"),
    ("writes — only writes cached; reads stream straight from the remote", "writes"),
    ("minimal — only files opened read/write are cached", "minimal"),
    ("off — no cache; many apps can't write files", "off"),
]


def rclone_cache_dir() -> Path:
    return Path(os.environ.get("XDG_CACHE_HOME") or HOME / ".cache") / "rclone"


def suggest_cache_size(preset_gb: int) -> str:
    """The preset's cache size, capped at a quarter of the free space where rclone keeps its cache."""
    probe = rclone_cache_dir()
    while not probe.exists() and probe != probe.parent:
        probe = probe.parent
    try:
        free_gb = shutil.disk_usage(probe).free / 1024 ** 3
    except OSError:
        return f"{preset_gb}G"
    return f"{max(1, min(preset_gb, int(free_gb * 0.25)))}G"


def detect_mount_preset(m: dict) -> str:
    for pid, p in MOUNT_PRESETS.items():
        if all(str(m.get(k, "")) == v for k, v in p["values"].items()):
            return pid
    return MOUNT_CUSTOM


def split_remote_spec(spec: str) -> tuple[str, str]:
    """'gdrive:Movies/4K' -> ('gdrive:', 'Movies/4K')."""
    if ":" not in spec:
        return "", spec
    name, _, sub = spec.partition(":")
    return name + ":", remote_path(sub)


def safe_unit_slug(text: str, fallback: str = "mount") -> str:
    """Letters, digits, - and _ only: a ':' from a remote name ("nas:") must never reach a unit name."""
    return re.sub(r"[^A-Za-z0-9_-]+", "-", text or "").strip("-_") or fallback


def default_mount_name(remote_spec: str) -> str:
    name, sub = split_remote_spec(remote_spec)
    return safe_unit_slug("-".join(x for x in (name.rstrip(":"), sub.replace("/", "-")) if x), "mount")


def fix_mount_unit_names(state: dict) -> list[str]:
    """Rename mounts saved with unsafe names (rclone-mount-nas:.service) to safe, unique ones."""
    notes: list[str] = []
    mounts = state.get("mounts", [])
    taken = {m["name"] for m in mounts}
    for m in mounts:
        if m.get("scope", "user") != "user":
            continue
        unit = m.get("unit_name") or f"rclone-mount-{m['name']}.service"
        if not unit.startswith("rclone-mount-"):
            continue  # a unit someone else named; leave it
        if re.fullmatch(r"[A-Za-z0-9_-]+", m["name"]) and unit == f"rclone-mount-{m['name']}.service":
            continue
        old_path = Path(m.get("unit_path") or SYSTEMD_USER_DIR / unit)
        if mount_file_ours(old_path) is False:
            continue  # (named like ours, but made by someone else)
        taken.discard(m["name"])
        new = unique_slug(safe_unit_slug(m["name"]) if m["name"].strip(":") else default_mount_name(m["remote"]),
                          taken)
        _, enabled = run_systemctl_user("is-enabled", unit)
        _, active = run_systemctl_user("is-active", unit)
        run_systemctl_user("disable", "--now", unit)
        m.update(mount_with_own_flags(m))
        if old_path.exists() and old_path.parent == SYSTEMD_USER_DIR:
            old_path.unlink()
        m["name"] = new
        taken.add(new)
        p = generate_mount_service(m)
        m["unit_name"], m["unit_path"] = p.name, str(p)
        run_systemctl_user("daemon-reload")
        if enabled.strip() == "enabled" or active.strip() == "active":
            run_systemctl_user("enable", "--now", p.name)
        run_systemctl_user("reset-failed", unit)
        notes.append(f"{unit} → {p.name}")
    if notes:
        save_state(state)
    return notes


# --- FILE GENERATORS (MOUNT, SYNC & RESTIC BACKUP) ---
def generate_mount_service(mount: dict) -> Path:
    SYSTEMD_USER_DIR.mkdir(parents=True, exist_ok=True)
    if mount.get("extra_args") is None:      # (settings from before they were kept: from the unit itself)
        mount["extra_args"] = mount_with_own_flags(mount).get("extra_args") or []
    mount["name"] = safe_unit_slug(mount["name"])  # e.g. "nas:" made "rclone-mount-nas:.service"
    service_name = f"rclone-mount-{mount['name']}.service"
    service_path = SYSTEMD_USER_DIR / service_name

    fusermount_bin = shutil.which("fusermount3") or shutil.which("fusermount") or "/bin/fusermount"
    rclone_bin = shutil.which("rclone") or "/usr/bin/rclone"

    vfs_mode = mount.get("vfs_cache_mode", "full")
    cache_size = mount.get("cache_size", "10G")
    cache_age = mount.get("cache_age", "48h")
    dir_cache = mount.get("dir_cache_time", "60s")
    poll_interval = mount.get("poll_interval", "30s")
    buffer_size = mount.get("buffer_size", "64M")
    read_ahead = mount.get("read_ahead", "128M")
    transfers = mount.get("transfers", "8")
    # Older entries don't have these; leave the flag out so rclone keeps its own default.
    extra_flags = "".join(
        f" \\\n  {flag} {mount[key]}"
        for key, flag in (("read_chunk_size", "--vfs-read-chunk-size"),
                          ("read_chunk_limit", "--vfs-read-chunk-size-limit"),
                          ("attr_timeout", "--attr-timeout"))
        if str(mount.get(key) or "").strip()
    )

    def sd(v) -> str:    # (a value inside "…" in a unit: % and $ would be expanded by systemd, " would end it)
        return str(v).replace("%", "%%").replace("$", "$$").replace("\\", "\\\\").replace('"', '\\"')
    # an encrypted rclone config: its stored password read by rclone itself, from the file (never on a command line),
    # and never a question — a mount used to fail and restart every 5 seconds, for ever
    pw = str(RCLONE_PASS_FILE)
    pwflags = (f' \\\n  --password-command "cat {sd(pw)}"' if " " not in pw else "") + " \\\n  --ask-password=false"
    # the flags the app has no box for, as they were (%h, $$ and so on are systemd's: not escaped again)
    extra = [str(x) for x in mount["extra_args"]]
    extra_flags += "".join(" \\\n  " + (x if re.fullmatch(r"[\w@%+=:,./$-]+", x) else
                                         '"' + x.replace("\\", "\\\\").replace('"', '\\"') + '"') for x in extra)
    has = {x.split("=", 1)[0] for x in extra}
    fixed = {k: "" if k in has else f"  {k} {v} \\\n" for k, v in MOUNT_OWN_FLAGS.items()}
    if "--password-command" in has:
        pwflags = " \\\n  --ask-password=false"
    content = f"""[Unit]
Description=Rclone Mount ({mount['name']})
After=network-online.target
Wants=network-online.target

[Service]
Type=notify
Environment="RCLONE_CONFIG={str(rclone_config_path()).replace("%", "%%").replace(chr(34), chr(92) + chr(34))}"
ExecStartPre=-{fusermount_bin} -uz "{sd(mount['mount_point'])}"
ExecStartPre=/bin/mkdir -p "{sd(mount['mount_point'])}"
ExecStart={rclone_bin} mount "{sd(mount['remote'])}" "{sd(mount['mount_point'])}" \\
  --vfs-cache-mode {vfs_mode} \\
  --vfs-cache-max-size {cache_size} \\
  --vfs-read-ahead {read_ahead} \\
  --vfs-cache-max-age {cache_age} \\
  --dir-cache-time {dir_cache} \\
  --poll-interval {poll_interval} \\
{fixed["--vfs-cache-poll-interval"]}  --buffer-size {buffer_size} \\
{fixed["--multi-thread-streams"]}  --transfers {transfers}{extra_flags}{pwflags}
ExecStop={fusermount_bin} -uz "{sd(mount['mount_point'])}"
Restart=on-failure
RestartSec=5

[Install]
WantedBy=default.target
"""
    put_file(service_path, content, None)
    return service_path


def _bash_dq(value: str) -> str:
    """Escape a value for use inside a bash double-quoted string."""
    return (
        str(value).replace("\\", "\\\\").replace('"', '\\"').replace("$", "\\$").replace("`", "\\`")
    )


