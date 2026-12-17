# =========================================================================================
# --- 🚦 UPTIME MONITOR (core part): what's shown and reported — the checks themselves are the uptime add-on ---
# =========================================================================================
WATCH_UNIT = "backupmanager-watch"
WATCH_STATE = CONFIG_DIR / "watch-state.json"
WATCH_TYPES = {
    "container": "🐳 Container", "vm": "🖥 Virtual machine", "service": "⚙️ systemd service",
    "ping": "📶 Ping (IP / host)", "tcp": "🔌 Port open (host:port)", "http": "🌐 Web page (URL)",
}


def url_secrets_hidden(text: str) -> str:
    """A monitored address's login or token never goes out in an alert (they're read on phones, in chat channels):
    https://user:pw@host → https://host, ?token=abc → ?token=***."""
    return _strip_logins(str(text or ""))



WATCH_MISSING_STAMP = CONFIG_DIR / "uptime-addon-missing"   # {"first": when it was first missing, "alerted": when told}
WATCH_MISSING_GRACE = 1200   # an update swaps the timers' script at once; the app fetches the add-on when it next starts


def uptime_timer_file_ok() -> tuple[bool, str]:
    """Can the every-minute run load the uptime add-on? It runs ~/.config/backupmanager/bin/backupmanager.py, which
    only finds the file in MODULES_DIR (a modules/ folder next to a checkout doesn't count for it)."""
    f = MODULES_DIR / MODULE_INDEX["uptime"]["file"]
    try:
        if module_accepts("uptime", _sha256_bytes(f.read_bytes()), MODULES_DIR) is not None:   # (an add-on update too)
            return True, ""
        return False, f"{f} doesn't match this version of backupmanager"
    except OSError:
        return False, f"{f} isn't there"


def watch_module_missing(state: dict, what: str, outbox: bool = True) -> int:
    """--watch / --status-web when the uptime add-on's file is missing or doesn't match this version (an update
    half-done, a file removed). Never downloads. --watch: root's notes in the 📮 outbox still go out (this run used
    to deliver them too) and exits 1. You're told through your alert channels once it's been missing for
    WATCH_MISSING_GRACE (right after an update the app fetches it on its next start), then once a day.
    --status-web (outbox=False) exits 0: its service restarts on failure, every 15 s, for ever — the app restarts
    it once the file is back."""
    _f, why = module_file("uptime")
    why = why or "its file isn't on this computer"
    print(f"⚠️ 🚦 Uptime monitor: {what} can't run — {why}. Open backupmanager once: it fetches the checked file "
          "(🧩 Plugins).", file=sys.stderr)
    if outbox:
        with contextlib.suppress(Exception):
            deliver_outbox(state, budget=15)
    try:
        st = json.loads(WATCH_MISSING_STAMP.read_text())
        st = st if isinstance(st, dict) else {}
    except (OSError, ValueError):
        st = {}
    now = time.time()
    first, alerted = float(st.get("first") or now), float(st.get("alerted") or 0)
    send = now - first >= WATCH_MISSING_GRACE and now - alerted > 86400
    with contextlib.suppress(OSError):
        WATCH_MISSING_STAMP.parent.mkdir(parents=True, exist_ok=True)
        WATCH_MISSING_STAMP.write_text(json.dumps({"first": first, "alerted": now if send else alerted,
                                                   "why": why}) + "\n")
    if send:
        with contextlib.suppress(Exception):
            send_notifications(state, f"⚠️ Uptime monitor paused ({socket.gethostname()})",
                               f"{what[0].upper() + what[1:]} can't run: {why}. Nothing is being watched until you "
                               "open backupmanager once — it fetches the checked add-on file (🧩 Plugins) and the "
                               "checks carry on.", ok=False, source="Uptime Monitor")
    return 1 if outbox else 0


def _fmt_dur(sec: float) -> str:
    sec = int(sec)
    if sec < 90:
        return f"{sec}s"
    if sec < 5400:
        return f"{sec // 60} min"
    if sec < 172800:
        return f"{sec // 3600} h {sec % 3600 // 60} min"
    return f"{sec // 86400} days"


def load_watch_state() -> dict:
    try:
        return json.loads(WATCH_STATE.read_text())
    except (OSError, ValueError):
        return {}


WATCH_HUNG: list[str] = []   # checks still stuck after the deadline (--watch then exits without waiting for them)


def health_jobs(state: dict) -> list[tuple[str, dict]]:
    """The backup jobs the health checks look at."""
    return [("restic", j) for j in state.get("restic_jobs", [])] + \
        [(j.get("engine", "borg"), j) for j in state.get("backup_jobs", [])] + \
        [("backrest", j) for j in state.get("backrest_jobs", [])]


MON_ICON = {"up": "🟢", "down": "🔴", "pending": "🟡", "paused": "⏸", "unknown": "⚪"}


def monitor_rows(state: dict, ws: dict | None = None) -> list[dict]:
    ws = load_watch_state() if ws is None else ws
    now, out = time.time(), []
    for m in state.get("monitors", []):
        st = ws.get(m["id"], {})
        on = m.get("enabled", True)
        hist = st.get("hist", "")
        since = st.get("up_since") or st.get("down_since")
        out.append({"name": m["name"], "type": m["type"],
                    "type_label": WATCH_TYPES.get(m["type"], m["type"]).split(" ", 1)[-1], "target": m["target"],
                    "status": (st.get("status") or "unknown") if on else "paused", "enabled": on,
                    "detail": (st.get("detail") or "") + ((" · 🔒 certificate EXPIRED" if st["cert_days"] <= 0 else
                                                           f" · 🔒 certificate: {int(st['cert_days'])} day(s) left")
                                                          if st.get("cert_days") is not None and st["cert_days"] < 30
                                                          else ""), "ms": st.get("ms"),
                    "uptime": round(100 * hist.count("1") / len(hist), 2) if hist else None,
                    "for_s": round(max(0, now - since)) if since and on else None, "last_check": st.get("last_check")})
    return out


def everything_report(state: dict) -> tuple[str, int]:
    """📄 Health report of everything: monitors, backups, space. (text, how many need attention)"""
    lines = [f"Health report — {socket.gethostname()}, {time.strftime('%Y-%m-%d %H:%M')}", ""]
    bad = 0
    mons = monitor_rows(state)
    if mons:
        down = [m for m in mons if m["status"] == "down"]
        bad += len(down)
        lines.append(f"🚦 Monitors — {len(mons)}" + (f", 🔴 {len(down)} down" if down else ", none down"))
        for m in mons:
            how = ("paused — not checked" if not m["enabled"] else
                   f"{m['status']} for {_fmt_dur(m['for_s'])}" if m["for_s"] is not None else m["status"])
            lines.append(f"  {MON_ICON.get(m['status'], '⚪')} {m['name']} ({m['type_label']}) — {how}"
                         + (f", {m['uptime']}% up over its last checks" if m["uptime"] is not None and m["enabled"] else "")
                         + (f": {m['detail']}" if m["detail"] and m["status"] in ("down", "pending") else ""))
        lines.append("")
    text, nb = health_report(state)
    bad += nb
    lines += ["🛟 Backups" + (f" — {nb} need attention" if nb else ""), *("  " + x for x in text.splitlines()), ""]
    look = needs_a_look(state)
    bad += len(look)
    if look:
        lines += ["🔄 Syncs and other jobs that need a look", *(f"  ⚠️ {x}" for x in look), ""]
    try:
        un = backup_anomalies(state)
    except Exception:  # noqa: BLE001
        un = []
    if un:
        bad += len(un)
        lines += ["🧐 Unusual backups (compared with each job's earlier runs)"]
        lines += [f"  {a['name']} ({a['kind']}): " + "; ".join(a["why"]) for a in un] + [""]
    try:
        fc = [r for r in disk_forecast(state) if r["days"] is not None or r["free"] is not None]
    except Exception:  # noqa: BLE001
        fc = []
    if fc:
        lines += ["💾 Space at the destinations", *("  " + x for x in forecast_text(fc).splitlines()), ""]
    return "\n".join(lines).rstrip() + "\n", bad


# --- 🌐 status web page: opt-in, read-only, password-protected ---
STATUS_UNIT = "backupmanager-status"
STATUS_DEFAULTS = {"enabled": False, "bind": "127.0.0.1", "port": 8787, "show_targets": False, "actions": False,
                   "act_report": True, "act_check": True, "act_backup": []}


def status_cfg(state: dict) -> dict:
    return {**STATUS_DEFAULTS, **(state.get("status_web") or {})}


def status_data(state: dict, show_targets: bool | None = None) -> dict:
    show = status_cfg(state)["show_targets"] if show_targets is None else show_targets
    mons = monitor_rows(state)
    if not show:
        for m in mons:
            m.pop("target", None)
            m["detail"] = "" if m["type"] in ("http", "tcp", "ping") else m["detail"]
    for m in mons:     # (shown: never its login or token — the page may be open to your whole network)
        if "target" in m:
            m["target"] = url_secrets_hidden(m["target"])
        m["detail"] = url_secrets_hidden(m.get("detail") or "")
    backups = [{"name": r["name"], "kind": r["kind"], "flag": health_flag(r), "schedule": r["schedule"],
                "last_success": r["last_success"], "last_ok": r["last_ok"], "checked": not r.get("off"),
                "overdue": r["stale"]} for r in backup_health(state)]
    down = sum(m["status"] == "down" for m in mons)
    bbad = sum(b["flag"] in ("❌", "⚠️") for b in backups)
    try:
        unusual = [{"name": a["name"], "kind": a["kind"], "why": a["why"]} for a in backup_anomalies(state)]
    except Exception:  # noqa: BLE001
        unusual = []
    return {"app": "backupmanager", "version": APP_VERSION, "host": socket.gethostname(), "time": int(time.time()),
            "ok": not down and not bbad and not unusual, "monitors_down": down, "backups_need_attention": bbad,
            "unusual_backups": unusual, "monitors": mons, "backups": backups}


# --- 🔌 free ports: never step on another service ---
POPULAR_PORTS = {
    3000: "Grafana and many web apps", 3001: "Uptime Kuma", 5000: "many web apps", 5001: "Synology DSM",
    5678: "n8n", 8000: "many web apps", 8006: "Proxmox VE", 8007: "Proxmox Backup Server", 8080: "many web apps",
    8081: "many web apps", 8096: "Jellyfin", 8123: "Home Assistant", 8200: "Duplicati", 8384: "Syncthing",
    8443: "HTTPS (alternative)", 8888: "many web apps", 9000: "Portainer / MinIO", 9001: "MinIO console",
    9090: "Prometheus / Cockpit", 9100: "Prometheus node_exporter", 9443: "Portainer", 9898: "Backrest",
    11434: "Ollama", 19999: "Netdata", 32400: "Plex", 51515: "Kopia UI",
}


def parse_ss_listen(text: str) -> dict[int, str]:
    """`ss -Hltnp` → {port: program}."""
    out: dict[int, str] = {}
    for line in text.splitlines():
        parts = line.split()
        if len(parts) < 4:
            continue
        local = parts[3] if parts[0] == "LISTEN" else parts[2]
        m = re.search(r":(\d+)$", local)
        if not m:
            continue
        who = re.search(r'users:\(\("([^"]+)"', line)
        out.setdefault(int(m.group(1)), who.group(1) if who else "a program of another user (or the system)")
    return out


def listening_ports() -> dict[int, str]:
    """TCP ports something on this computer listens on → which program (when it can be seen)."""
    rc, txt = _run_quiet(["ss", "-Hltnp"], timeout=10)
    if rc == 0 and txt.strip():
        return parse_ss_listen(txt)
    out: dict[int, str] = {}
    for f in ("/proc/net/tcp", "/proc/net/tcp6"):
        try:
            for line in Path(f).read_text().splitlines()[1:]:
                parts = line.split()
                if len(parts) > 3 and parts[3] == "0A":
                    out.setdefault(int(parts[1].rsplit(":", 1)[1], 16), "a program (ss isn't installed to say which)")
        except OSError:
            pass
    return out


# --- 🧐 unusual backups (a ransomware hint): far more changed files, far more data, or far fewer files ---
ANOMALY_SEEN = CONFIG_DIR / "anomaly-seen.json"
_SIZE_UNITS = {"B": 1, "KiB": 1024, "MiB": 1024 ** 2, "GiB": 1024 ** 3, "TiB": 1024 ** 4,
               "kB": 1000, "KB": 1000, "MB": 1000 ** 2, "GB": 1000 ** 3, "TB": 1000 ** 4}


def parse_run_stats(text: str) -> dict | None:
    """From one backup log: files new+changed, files in total, bytes added. (restic; borg best effort)"""
    ch = tot = add = None
    for m in re.finditer(r"^Files:\s+(\d+) new,\s+(\d+) changed,\s+(\d+) unmodified", text, re.M):
        a, b, c = (int(x) for x in m.groups())
        ch, tot = max(ch or 0, a + b), max(tot or 0, a + b + c)
    for m in re.finditer(r"^Added to the repository:\s+([\d.]+)\s+([KMGT]?i?B)\b", text, re.M):
        add = max(add or 0, float(m.group(1)) * _SIZE_UNITS.get(m.group(2), 1))
    if add is None:
        m = re.search(r"^This archive:\s+\S+\s+\S+\s+\S+\s+\S+\s+([\d.]+)\s+([kKMGT]?B)\b", text, re.M)
        if m:
            add = float(m.group(1)) * _SIZE_UNITS.get(m.group(2), 1)
    if tot is None:
        m = re.search(r"^Number of files:\s+(\d+)", text, re.M)
        tot = int(m.group(1)) if m else None
    if ch is None and tot is None and add is None:
        return None
    return {"changed": ch, "total": tot, "added": add}


def _median(xs: list) -> float | None:
    xs = sorted(x for x in xs if x is not None)
    if not xs:
        return None
    n = len(xs)
    return xs[n // 2] if n % 2 else (xs[n // 2 - 1] + xs[n // 2]) / 2


def run_anomaly(last: dict, prev: list[dict], factor: float = 5) -> list[str]:
    why = []
    mc = _median([p.get("changed") for p in prev])
    if last.get("changed") is not None and mc is not None and last["changed"] > max(factor * mc, 200):
        why.append(f"{last['changed']} files new or changed — usually about {int(mc)}")
    ma = _median([p.get("added") for p in prev])
    if last.get("added") is not None and ma is not None and last["added"] > max(factor * ma, 500 * 1024 ** 2):
        why.append(f"{human_size(last['added'])} added — usually about {human_size(ma)}")
    mt = _median([p.get("total") for p in prev])
    if last.get("total") is not None and mt and mt >= 50 and last["total"] < 0.7 * mt:
        why.append(f"only {last['total']} files backed up — usually about {int(mt)} (deleted? a folder or drive "
                   "missing?)")
    return why


def backup_anomalies(state: dict) -> list[dict]:
    factor = float(notify_cfg(state).get("anomaly_factor") or 5)
    out = []
    for kind, j in health_jobs(state):
        if j.get("health_off"):
            continue
        log_dir, slug = _job_logs(kind, j)
        try:
            pat = re.compile(rf"^{re.escape(slug)}-\d{{4}}-\d\d-\d\d")
            logs = sorted((p for p in Path(log_dir).glob(f"{slug}-*.log") if pat.match(p.name)),
                          key=lambda p: p.stat().st_mtime)[-16:]
        except OSError:
            continue
        runs = []
        for lp in logs:
            try:
                with open(lp, "rb") as fh:
                    fh.seek(max(0, lp.stat().st_size - 40000))
                    st = parse_run_stats(fh.read().decode("utf-8", "replace"))
            except OSError:
                st = None
            if st:
                runs.append((lp, st))
        if len(runs) < 5:
            continue
        why = run_anomaly(runs[-1][1], [r for _p, r in runs[:-1]], factor)
        if why:
            out.append({"kind": kind, "name": j.get("plan_id") or j["name"], "job": j, "log": str(runs[-1][0]),
                        "why": why})
    return out


ANOMALY_HINT = ("If you didn't expect this, look before anything else happens: ransomware encrypts or renames many "
                "files at once, and a missing drive or folder looks like mass deletion. 🔍 What changed between two "
                "backups shows which files. Older backups stay until your keep rules prune them — restore from one "
                "made before this.")


def anomaly_alerts(state: dict, wait: bool = True) -> int:
    """Tell about unusual backups, each once — counted as said when somebody got it. wait: try for a few minutes (the daily
    check, right after waking from sleep); never at the end of a backup, which would be held up."""
    if not notify_cfg(state).get("anomaly_alerts", True):
        return 0
    try:
        seen = set(json.loads(ANOMALY_SEEN.read_text()))
    except (OSError, ValueError):
        seen = set()
    n = 0
    for a in backup_anomalies(state):
        if a["log"] in seen:
            continue
        if (a.get("job") or {}).get("alert") == "off":
            seen.add(a["log"])
            continue
        title, text = f"🧐 Unusual backup: {a['name']} on {socket.gethostname()}", \
            "\n".join("• " + w for w in a["why"]) + "\n\n" + ANOMALY_HINT
        if wait:
            told = send_overdue(state, title, text, source="Unusual-backup check")
            wait = told          # (nobody reached in all that time: the next ones aren't waited for again)
        else:
            rep: dict = {}
            told = not send_notifications(state, title, text, source="Unusual-backup check", report=rep) or bool(rep.get("sent"))
        if told:
            seen.add(a["log"])
            n += 1
    with contextlib.suppress(OSError, ValueError):     # (a backup that ended while this waited for the network told of its own)
        seen |= set(json.loads(ANOMALY_SEEN.read_text()))
    try:
        ANOMALY_SEEN.write_text(json.dumps(sorted(seen)[-500:]))
    except OSError:
        pass
    return n


# --- 🤖 The AI assistant was retired in 2026.12.10.241 (the trim): its key and settings are removed once ---
AI_KEY_FILE = CONFIG_DIR / "ai-key"


def retire_ai_assistant(state: dict) -> tuple[bool, str]:
    """Once, on start: the retired AI assistant leaves nothing behind — its key file deleted, its settings dropped.
    → (something changed — save the settings, the note to show: '' = nothing to say). The key may still work at the
    provider: said. A key file that couldn't be deleted is said too, with its path (asked again at the next start)."""
    had_key = AI_KEY_FILE.exists() or AI_KEY_FILE.is_symlink()
    prov = str((state.get("ai") or {}).get("provider") or "")
    changed = "ai" in state
    state.pop("ai", None)
    if not had_key:
        return changed, ("🤖 The AI assistant was retired (it wasn't part of what this app is for). Its settings were "
                         "removed; nothing else changes." if prov not in ("", "off") else "")
    with contextlib.suppress(OSError):
        AI_KEY_FILE.unlink()
    if AI_KEY_FILE.exists() or AI_KEY_FILE.is_symlink():
        return changed, (f"🤖 The AI assistant was retired, but its API key file couldn't be deleted: remove {AI_KEY_FILE} "
                         "by hand. If you made the key for backupmanager, revoke it at your AI provider too.")
    return True, ("🤖 The AI assistant was retired (it wasn't part of what this app is for).\n\nIts API key was deleted "
                  "from this computer. It may still work at your AI provider: if you made it for backupmanager, revoke "
                  "it there (the provider's API keys page). Config backups made before still contain it.\n\nNothing "
                  "else changes: your backups, syncs and alerts work as before.")


# --- ⏱ how long getting everything back takes (the owner, 2026-12-14: no prices at all — they change, and a wrong
# figure in a backup tool is worse than none; the provider's own page has the real ones)
def restore_rows(state: dict) -> list[dict]:
    mbps = float(state.get("dl_mbps") or 100)
    sizes = state.get("repo_sizes") or {}
    out = []
    for kind, j in health_jobs(state):
        size = (sizes.get(f"{kind}:{j['name']}") or {}).get("bytes")
        repos = [d.get("uri", "") for d in br_dests(j)] if kind == "backrest" else [r["repo"] for r in restic_repos(j)]
        for repo in repos:
            local = repo.startswith(("/", "~"))
            out.append({"job": j.get("plan_id") or j["name"], "repo": repo, "size": size, "local": local,
                        "hours": None if (local or not size) else size * 8 / (mbps * 1e6) / 3600})
    return out


def restore_times_text(state: dict) -> str:
    rows = restore_rows(state)
    if not rows:
        return "No backup jobs."
    mbps = float(state.get("dl_mbps") or 100)
    lines = [f"(at a download speed of {mbps:g} Mbit/s; sizes as last measured)"]
    for r in rows:
        if not r["size"]:
            lines.append(f"• {r['job']} → {_no_login(r['repo'])}: size not measured yet (≡ Actions › Measure Repository Size)")
            continue
        t = r["hours"]
        when = "local — as fast as the disk" if r["local"] else \
            (f"about {t:.1f} h" if t < 48 else f"about {t / 24:.1f} days")
        lines.append(f"• {r['job']} → {_no_login(r['repo'])}: {human_size(r['size'])} — a full restore: {when}")
    if any(not r["local"] for r in rows):
        lines.append("Cloud storage may also charge for downloading — your provider's price page says how much.")
    return "\n".join(lines)


# --- ✉️ emergency access: what someone you trust needs to get your files back if you can't ---
def emergency_kit_html(state: dict, picks: list[tuple[str, dict]], person: str, owner: str, include_pw: bool,
                       where_pw: str, message: str) -> str:
    esc = html.escape
    pws = {}
    if include_pw:
        for _what, where, secret in password_sheet(state):
            # (the repository's own password — a rest-server's login is another row, and took its place)
            if "repository" in _what:
                pws[where.split(" → ", 1)[-1]] = secret
    rtypes = {x["name"].rstrip(":"): x["type"] for x in get_rclone_remotes_detailed()}
    parts, need = [], []       # need: the programs these backups take, in the order they come up
    for kind, j in picks:
        name = j.get("plan_id") or j["name"]
        what = ", ".join(br_live_paths(j) if kind == "backrest" else job_sources(j))
        repos = [d.get("uri", "") for d in br_dests(j)] if kind == "backrest" else [r["repo"] for r in restic_repos(j)]
        tool = "restic" if kind in ("restic", "backrest") else kind
        rows = []
        need += [tool] + (["gpg"] if tool == "tar" and j.get("encrypt") else [])
        for full in repos:
            repo = _no_login(full)     # (a login in the address is a password too: only on a page that holds them)
            shown = full if include_pw else repo
            # (a tar job writes its cloud address without "rclone:" — the same rule as its script's is_remote)
            spec = repo[7:] if repo.startswith("rclone:") else \
                repo if tool == "tar" and ":" in repo and not repo.startswith(("/", "~")) else ""
            need += ["rclone"] if spec else []
            reach = ("an rclone cloud account '" + spec.split(":")[0] + "' (" +
                     rtypes.get(spec.split(":")[0], "cloud") + ") — you need its login" if spec
                     else "a disk: plug it in" if repo.startswith(("/", "~")) else "a server / cloud — you need its login")
            pw = (pws.get(full) or pws.get(repo)) if include_pw else None
            at = shlex.quote(shown)    # (a folder like "/mnt/My Passport" must survive being pasted)
            cmd = (f"{tool} -r {at} snapshots\n{tool} -r {at} restore latest --path {shlex.quote(what.split(', ')[0])} "
                   "--target ~/Recovered" if tool == "restic" and kind == "restic" else
                   f"{tool} -r {at} snapshots\n{tool} -r {at} restore ID-FROM-THE-LIST --target ~/Recovered"
                   if tool == "restic" else f"borg list {at}\nmkdir -p ~/Recovered && cd ~/Recovered\n"
                   f"borg extract {at}::NAME-FROM-THE-LIST" if tool == "borg" else
                   (f"rclone lsf {at}\nmkdir -p ~/Recovered && cd ~/Recovered\n"
                    f"rclone copy {at}{'' if shown.endswith((':', '/')) else '/'}NEWEST-FILE .\n"
                    "tar -xpf NEWEST-FILE\n" if spec else
                    f"ls {at}\nmkdir -p ~/Recovered\ntar -xpf {at}/NEWEST-FILE -C ~/Recovered\n") +
                   "(a name ending in .gpg: first  gpg -d FILE.gpg > FILE  — it asks for the password)" if tool == "tar" else
                   (f"kopia repository connect filesystem --path {at}" if shown.startswith("/") else
                    f"kopia repository connect rclone --remote-path={shlex.quote(spec)}" if spec else
                    f"kopia repository connect …   (its address: {shown})") +
                   "\nkopia snapshot list --all\nkopia snapshot restore ID-FROM-THE-LIST ~/Recovered")
            rows.append(f"<li><b>{esc(shown)}</b> — {esc(reach)}" + (" (its address needs your login: user:password@ "
                        "after the //)" if shown != full else "") + "<br>Password: " +
                        (f"<code class=pw>{esc(pw)}</code>" if pw else esc(where_pw or "ask — it isn't on this page")) +
                        f"<pre>{esc(cmd)}</pre></li>")
        parts.append(f"<h2>{esc(name)}</h2><p>What's in it: {esc(what)}</p><p>Copies (any one is enough):</p>"
                     f"<ol>{''.join(rows)}</ol>")
    install = {
        "restic": "Install <b>restic</b> (restic.net — Windows, Mac and Linux; it's free).",
        "borg": "Install <b>Borg</b> (borgbackup.org; on Linux the package is often called borgbackup; it's free). It "
                "runs on Linux and on a Mac, not in plain Windows: there, use WSL (Linux inside Windows) or borrow a "
                "Linux computer.",
        "kopia": "Install <b>kopia</b>, the command-line program (kopia.io — Windows, Mac and Linux; it's free).",
        "tar": "<b>tar</b> is there already on Linux and on a Mac (Windows: use WSL, Linux inside Windows). For files "
               "ending in .zst, also install <b>zstd</b>.",
        "gpg": "Install <b>gpg</b> (gnupg.org; most Linux computers have it) for the files ending in .gpg.",
        "rclone": "For copies in a cloud account through rclone, install <b>rclone</b> (rclone.org) and run "
                  "<code>rclone config</code> once to add that account with its login, under the same name as below."}
    steps = "".join(f"<li>{install[t]}</li>" for t in dict.fromkeys([t for t in need if t != "rclone"] + need)
                    if t in install)
    warn = ("<p class=warn><b>This page contains passwords.</b> Anyone holding it can read these backups. Keep it "
            "sealed, in a safe place — not on this computer.</p>" if include_pw else
            "<p>This page holds no passwords — they're kept where it says below.</p>")
    return (f"<!DOCTYPE html><html><head><meta charset='utf-8'><title>For {esc(person)}: getting {esc(owner)}'s files "
            "back</title><style>body{font-family:system-ui,sans-serif;max-width:46rem;margin:2rem auto;padding:0 1rem;"
            "line-height:1.5}pre{background:#f4f4f4;padding:.5rem;white-space:pre-wrap}.pw{font-size:1.1rem;"
            "background:#ffe;padding:.1rem .3rem}.warn{border:2px solid #c33;padding:.6rem}h2{border-bottom:1px solid "
            "#999}</style></head><body>"
            f"<h1>For {esc(person)}: how to get {esc(owner)}'s files back</h1>{warn}"
            + (f"<p><i>{esc(message)}</i></p>" if message else "") +
            f"<h2>1. Get the programs</h2><ul>{steps}</ul>"
            "<h2>2. Look, then restore</h2><p>Open a terminal (Windows: PowerShell) and use the commands under each "
            "backup below. The first shows the saved copies by date; the second brings the newest back into a folder "
            "called Recovered. It asks for the password.</p>" + "".join(parts) +
            f"<p style='margin-top:2rem;color:#666'>Made {time.strftime('%Y-%m-%d')} by backupmanager. Copies kept: "
            "make a new page after big changes.</p></body></html>")


# --- 🧾 command line: for scripts, cron and quick checks over ssh ---
CLI_CMDS = ("status", "list", "run", "doctor", "runbook", "restore-times", "costs", "help")


def run_cli(args: list[str]) -> int:
    args = [a for a in args if a != "--bootstrapped"]
    cmd, rest = args[0], args[1:]
    js = "--json" in rest
    state = load_state()
    if cmd == "help":
        print(CLI_HELP)
        return 0
    if cmd == "status":
        if js:
            print(json.dumps(status_data(state, show_targets=True), indent=1))
            return 0
        text, bad = everything_report(state)
        print(text)
        return 1 if bad else 0
    if cmd == "list":
        rows = [{"name": r["name"], "tool": r["kind"], "schedule": r["schedule"], "last_success": r["last_success"],
                 "flag": health_flag(r)} for r in backup_health(state)]
        rows += [{"name": sync_name(j), "tool": "sync", "schedule": j.get("schedule", ""), "last_success": None,
                  "flag": ""} for j in state.get("syncs", [])]
        if js:
            print(json.dumps(rows, indent=1))
        else:
            for r in rows:
                print(f"{r['flag'] or '·'} {r['name']:<34} {r['tool']:<20} {r['schedule'] or '—':<22} "
                      f"{fmt_age((time.time() - r['last_success']) / 86400) if r['last_success'] else ''}")
        return 0
    if cmd == "run":
        names = [a for a in rest if not a.startswith("--")]
        if not names:
            print("usage: backupmanager.py run NAME [--wait]")
            return 2
        hit = next(((k, j) for k, j in health_jobs(state) if (j.get("plan_id") or j["name"]) == names[0]), None)
        sj = next((j for j in state.get("syncs", []) if sync_name(j) == names[0]), None)
        wait = [] if "--wait" in rest else ["--no-block"]
        if hit and hit[0] == "backrest":
            cmd_ = ["sudo", "systemctl", "start", *wait, f"{br_unit_base(hit[1])}.service"]
        elif hit:
            cmd_ = ["systemctl", "--user", "start", *wait, f"{backup_unit_base(hit[0], hit[1]['name'])}.service"]
        elif sj:
            # (a scheduled sync's service has another name than a real-time one's; one without either: its script)
            root_ = sj.get("trigger") == "cron-root"
            if str(sj.get("trigger", "")).startswith("cron") and not sync_on_cron(sj):
                cmd_ = (["sudo", "systemctl"] if root_ else ["systemctl", "--user"]) + \
                    ["start", *wait, f"{sync_timer_base(sj)}.service"]
            else:
                cmd_ = (["sudo"] if root_ else []) + [str(sync_run_script(state, sj))]
        else:
            print(f"No job called {names[0]!r} — see: backupmanager.py list")
            return 2
        print("starting: " + " ".join(cmd_))
        return subprocess.run(cmd_).returncode
    if cmd == "doctor":
        rows = doctor_checks(state)
        if js:
            print(json.dumps([{**{k: v for k, v in r.items() if k != "ref"},       # (the whole job: its logins and cloud keys)
                               "ref": (r.get("ref") or {}).get("name") or (r.get("ref") or {}).get("id") or ""} for r in rows], indent=1, default=str))
        else:
            for r in rows:
                print(f"{r['sev']} {r['job']}: {r['problem']}  → {r['fix']}")
            if not rows:
                print("✅ Everything is still wired up.")
        return 1 if any(r["sev"] == "❌" for r in rows) else 0
    if cmd == "runbook":
        print(recovery_sheet_markdown(recovery_sheet(state)))
        return 0
    if cmd in ("restore-times", "costs"):    # ("costs": its old name)
        print(restore_times_text(state))
        return 0
    print(CLI_HELP)
    return 2


# --- 🔤 plain symbols: every emoji drawn with plain characters of the same width (no crooked lines) ---
PLAIN_SYMBOLS = False
PLAIN_MAP = {"✅": "ok", "❌": "XX", "⚠": "!", "❗": "!!", "🔴": "()", "🟢": "()", "🟡": "()", "⚪": "()",
             "✓": "v", "✗": "x", "✔": "v", "✖": "x", "⏸": "||", "▶": ">", "⭐": "**", "☆": "*", "★": "*",
             "🔑": "k-", "📁": "[]", "🗑": "x-", "🔄": "<>", "➕": "+ ", "🔍": "?-", "❓": "? "}


def plain_text(t: str) -> str:
    """Emoji → plain characters taking exactly the same width, U+FE0F dropped (the width is measured without it)."""
    if t.isascii():
        return t
    from rich.cells import cell_len
    out = []
    for ch in t:
        if ch in ("\ufe0f", "\u200d"):
            continue
        o = ord(ch)
        if o >= 0x1F000 or 0x2600 <= o <= 0x27BF or 0x2B00 <= o <= 0x2BFF or 0x23E9 <= o <= 0x23FA or ch in "⌚⌛":
            w = cell_len(ch)
            m = PLAIN_MAP.get(ch, "* " if w == 2 else "*")
            out.append((m + " " * w)[:w] if w else "")
        else:
            out.append(ch)
    return "".join(out)


def install_plain_symbols() -> None:
    """Every line Textual draws passes through Strip: replace emoji there (when switched on)."""
    try:
        from rich.segment import Segment as _Seg
        from textual.strip import Strip
    except ImportError:
        return
    if getattr(Strip, "_bm_plain", False):
        return
    orig = Strip.__init__

    def init(self, segments, cell_length=None):
        if PLAIN_SYMBOLS:
            segments = [_Seg(plain_text(sg.text), sg.style, sg.control)
                        if not sg.control and not sg.text.isascii() else sg for sg in segments]
        orig(self, segments, cell_length)
    Strip.__init__ = init
    Strip._bm_plain = True


