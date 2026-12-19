"""backupmanager module: uptime — the uptime monitor (every-minute checks of containers, VMs, services, hosts, web pages) and its status web page

BUILT by tools/build.py from the src/ pieces listed under "@module uptime" in src/PARTS: edit those,
not this file. It runs inside backupmanager.py's own namespace, after its SHA-256 matched the one
that version of backupmanager.py expects; its page methods are added to BackupManagerApp."""
MODULE_KIND = "namespace"


# --- 🚦 UPTIME MONITOR (add-on): the every-minute checks, their timer, and the opt-in status web page ---
def watch_check(m: dict) -> tuple[bool, str, float | None]:
    """One check: (up?, detail, response ms)."""
    t, target = m["type"], m["target"].strip()
    t0 = time.monotonic()
    ms = lambda: round((time.monotonic() - t0) * 1000, 1)  # noqa: E731
    try:
        if t == "container":
            cli = m.get("cli") or ("docker" if shutil.which("docker") else "podman")
            if not shutil.which(cli):
                return False, f"{cli} isn't installed here", None
            rc, out = _run_quiet([cli, "inspect", "-f", "{{.State.Status}} {{if .State.Health}}{{.State.Health.Status}}"
                                  "{{end}}", target], timeout=20)
            if rc != 0:
                return False, ("no such container" if "no such" in out.lower() else
                               f"{cli} couldn't be asked: {out.strip()[-120:]}"), None
            parts = out.split()
            st, health = (parts + ["", ""])[:2]
            if st != "running":
                return False, st or "not running", None
            if health == "unhealthy":
                return False, "running, but its health check says unhealthy", None
            return True, "running" + (f" ({health})" if health else ""), None
        if t == "vm":
            rc, out = _run_quiet(["virsh", "-c", m.get("uri") or "qemu:///system", "domstate", target], timeout=20)
            st = out.strip().splitlines()[0] if out.strip() else ""
            return (rc == 0 and st == "running"), (st or out.strip()[-120:] or "unknown"), None
        if t == "service":
            user = m.get("scope") == "user"
            rc, out = _run_quiet(["systemctl"] + (["--user"] if user else []) + ["is-active", target], timeout=15)
            return out.strip() == "active", out.strip() or "unknown", None
        if t == "ping":
            rc, out = _run_quiet(["ping", "-c", "2", "-W", "3", target], timeout=15)
            mm = re.search(r"= [\d.]+/([\d.]+)/", out)
            return rc == 0, ("answers" if rc == 0 else "no answer"), float(mm.group(1)) if mm else None
        if t == "tcp":
            host, _s, port = target.rpartition(":")
            with socket.create_connection((host.strip("[]"), int(port)), timeout=float(m.get("timeout") or 10)):
                return True, "port open", ms()
        if t == "http":
            import ssl
            import urllib.error
            import urllib.request
            ctx = None if m.get("verify_tls", True) else ssl._create_unverified_context()   # noqa: SLF001
            # (a login in the address — https://user:pw@host — sent the way the site expects; urllib doesn't, and the
            # check said "down". Unredirected: never carried along to wherever a redirect points)
            import base64
            import urllib.parse
            u = urllib.parse.urlsplit(target)
            auth = ""
            if u.username is not None:
                cred = f"{urllib.parse.unquote(u.username)}:{urllib.parse.unquote(u.password or '')}"
                auth = "Basic " + base64.b64encode(cred.encode()).decode()
                target = urllib.parse.urlunsplit(u._replace(netloc=u.netloc.rsplit("@", 1)[1]))
            # (a letter outside ASCII or a space in the address, as a browser shows it: sent the way a browser sends
            # it — urllib refused it, and a working page was "down". What's encoded already stays; never the host)
            u = urllib.parse.urlsplit(target)
            safe = "/%:=&?~#+!$,;'@()*[]"
            target = urllib.parse.urlunsplit(u._replace(path=urllib.parse.quote(u.path, safe=safe),
                                                        query=urllib.parse.quote(u.query, safe=safe), fragment=""))
            req = urllib.request.Request(target, headers={"User-Agent": "backupmanager-uptime"})
            if auth:
                req.add_unredirected_header("Authorization", auth)
            try:
                with urllib.request.urlopen(req, timeout=float(m.get("timeout") or 15), context=ctx) as r:
                    code, body = r.status, r.read(512_000).decode("utf-8", "replace")
            except urllib.error.HTTPError as e:   # (a 401 / 404 that counts as OK still has a page to look in)
                code = e.code
                try:
                    body = e.read(512_000).decode("utf-8", "replace")
                except Exception:  # noqa: BLE001
                    body = ""
            el = ms()
            ok_codes = m.get("codes") or "200-399"
            if not valid_status_codes(ok_codes):
                ok_codes = "200-399"   # a typo in the setting mustn't make a working site 'down' forever
            good = any((int(a) <= code <= int(b)) if "-" in part else code == int(part)
                       for part in ok_codes.split(",") if part.strip()
                       for a, _x, b in [part.strip().partition("-")])
            if not good:
                return False, f"HTTP {code}", el
            kw = (m.get("keyword") or "").strip()
            if kw and kw not in body:
                return False, f"HTTP {code}, but '{kw}' isn't on the page", el
            return True, f"HTTP {code}", el
    except Exception as e:  # noqa: BLE001
        return False, str(e)[:160] or type(e).__name__, None
    return False, f"unknown type {t}", None



CERT_WARN_DAYS = (14, 7, 3, 1)       # alerts as a site's certificate gets close to expiring



def cert_days_left(url: str, timeout: float = 10) -> float | None:
    """Days until an https site's certificate expires (None: not https, or it couldn't be read)."""
    import ssl
    import urllib.parse
    try:                    # (a mistyped address must never take the whole round down)
        u = urllib.parse.urlsplit(url)
        if u.scheme != "https" or not u.hostname:
            return None
        ctx = ssl.create_default_context()
        with socket.create_connection((u.hostname, u.port or 443), timeout=timeout) as s:
            with ctx.wrap_socket(s, server_hostname=u.hostname) as tls:
                na = (tls.getpeercert() or {}).get("notAfter")
        return (ssl.cert_time_to_seconds(na) - time.time()) / 86400 if na else None
    except Exception:  # noqa: BLE001 — a broken certificate already makes the web check itself fail
        return None



def cert_alert(name: str, url: str, days: float | None, st: dict) -> tuple[str, str] | None:
    """An alert when the certificate crossed the next warning step (14, 7, 3, 1 days) — once per step; a renewed
    certificate starts again. Updates st."""
    if days is None:
        return None
    st["cert_days"] = round(days, 1)
    if days > CERT_WARN_DAYS[0]:
        st.pop("cert_level", None)
        return None
    step = min(x for x in CERT_WARN_DAYS if days <= x)
    if st.get("cert_level") is not None and st["cert_level"] <= step:
        return None
    st["cert_level"] = step
    when = "has EXPIRED" if days <= 0 else f"expires in {max(1, int(days))} day(s)"
    return (f"🔒 Certificate of {name} {when}",
            f"{url}: its HTTPS certificate {when}. After that, browsers and apps refuse the site. Renew it (e.g. "
            "certbot renew, or check that automatic renewal runs).")



def watch_step(m: dict, st: dict, up: bool, detail: str, ms: float | None, now: float) -> list[tuple[str, str, bool]]:
    """Update one monitor's record with a check result; returns the alerts to send: (title, text, ok)."""
    out = []
    grace = float(m.get("grace_min", 2)) * 60
    rep = float(m.get("repeat_h", 6)) * 3600
    hist = (st.get("hist") or "") + ("1" if up else "0")
    st["hist"] = hist[-1440:]
    st["last_check"], st["detail"], st["ms"] = now, detail, ms
    if up:
        if "down_since" in st:
            if st.get("alerted"):
                out.append((f"🟢 {m['name']} is back", f"{m['name']} ({m['target']}) is up again after "
                            f"{_fmt_dur(now - st['down_since'])}. {detail}", True))
            st.pop("down_since", None)
            st.pop("alerted", None)
            st.pop("last_alert", None)
        st.setdefault("up_since", now)
        st["status"] = "up"
        return out
    st.pop("up_since", None)
    st.setdefault("down_since", now)
    down_for = now - st["down_since"]
    if down_for < grace:
        st["status"] = "pending"
        return out
    st["status"] = "down"
    if not st.get("alerted"):
        out.append((f"🔴 {m['name']} is down", f"{m['name']} ({WATCH_TYPES.get(m['type'], m['type'])}: {m['target']}) "
                    f"has been down for {_fmt_dur(down_for)}: {detail}", False))
        st["alerted"], st["last_alert"] = True, now
    elif rep > 0 and now - st.get("last_alert", now) >= rep:
        out.append((f"🔴 {m['name']} is still down", f"{m['name']} has been down for {_fmt_dur(down_for)}: {detail}",
                    False))
        st["last_alert"] = now
    return out



def valid_status_codes(text: str) -> bool:
    """'200-399' or '200,301,302' or '200-299, 401': whole status codes (100–599) and ranges."""
    if not re.fullmatch(r"\s*[1-5]\d\d(\s*-\s*[1-5]\d\d)?(\s*,\s*[1-5]\d\d(\s*-\s*[1-5]\d\d)?)*\s*", text or ""):
        return False
    # a range the wrong way round (399-200) would never match anything
    return all(int(a) <= int(b) for a, b in re.findall(r"(\d{3})\s*-\s*(\d{3})", text))



WATCH_DEADLINE = 45   # seconds for one round of checks (the unit may run for 110)



def _save_watch_state(ws: dict) -> None:
    """Written whole or not at all: each save goes through a temporary file of its own (the timer and the app's
    Check now may save at the same moment — a shared one could end up half one, half the other, and a broken file
    means forgotten alerts: a monitor that's still down alerts again, its 'is back' never comes)."""
    tmp = None
    try:
        fd, tmp = tempfile.mkstemp(dir=str(WATCH_STATE.parent), prefix=".watch-state-", suffix=".tmp")
        with os.fdopen(fd, "w") as fh:
            fh.write(json.dumps(ws))
        os.replace(tmp, WATCH_STATE)
        tmp = None
    except OSError:
        pass
    finally:
        if tmp:
            with contextlib.suppress(OSError):
                os.unlink(tmp)



def watch_clock_fix(st: dict, now: float, every: float = 60) -> None:
    """Times that lie ahead of now were noted while the computer's clock was wrong: until that date came, the monitor
    wasn't checked any more, or stayed 'pending' with no alert. Checked again now; up / down counts from now."""
    # (nothing was checked for a while, as when the computer slept or was off: that time doesn't count as "down", or one
    # failed check on either side of a night gave a "down for 8 h" at once)
    if st.get("status") == "pending" and now - st.get("last_check", now) > max(300, 3 * every):
        st["down_since"] = now
    for k in ("last_check", "cert_checked"):
        if st.get(k, 0) > now:
            st.pop(k)
    for k in ("up_since", "down_since", "last_alert"):
        if st.get(k, 0) > now:
            st[k] = now



def run_watch() -> int:
    """One round of checks (the timer runs this every minute)."""
    state = load_state()
    with contextlib.suppress(Exception):   # notes from root's jobs the outbox service hasn't sent yet
        deliver_outbox(state, budget=15)   # (a short turn: the outbox service has its own timer)
    mons = [m for m in state.get("monitors", []) if m.get("enabled", True)]
    ws = load_watch_state()
    now = time.time()
    run_start = time.monotonic()
    alerts = []
    due = []
    # an "is back" alert that reached nobody last time: sent again after this round's checks — only if it's still up
    back_pending = {m["id"]: (ws.get(m["id"]) or {}).pop("back_pending") for m in mons
                    if (ws.get(m["id"]) or {}).get("back_pending")}
    for m in mons:
        st = ws.setdefault(m["id"], {})
        every = max(1, int(m.get("every_min", 1))) * 60
        watch_clock_fix(st, now, every)
        if now - st.get("last_check", 0) < every - 5:
            continue
        due.append(m)
    # the longest-unchecked first: with more due than can be checked in one round, nobody is left out every time
    due.sort(key=lambda m: ws.get(m["id"], {}).get("last_check", 0))
    # All checks at once, with one deadline: when several targets are down (exactly when alerts matter), checking
    # them one after another took longer than the run may last — it was stopped before saving or alerting anything.
    if due:
        import concurrent.futures as cf
        pool = cf.ThreadPoolExecutor(max_workers=min(16, len(due)))
        futs = {pool.submit(watch_check, m): m for m in due}
        handled = set()

        def take(f) -> list:
            handled.add(f)
            try:
                up, detail, ms = f.result()
            except Exception as e:  # noqa: BLE001
                up, detail, ms = False, f"check failed: {e}", None
            prev = dict(ws[futs[f]["id"]])
            return [(futs[f]["id"], prev, a) for a in watch_step(futs[f], ws[futs[f]["id"]], up, detail, ms, now)]
        try:
            for f in cf.as_completed(futs, timeout=WATCH_DEADLINE):
                alerts += take(f)
        except cf.TimeoutError:
            for f, m in futs.items():
                if f in handled:
                    continue
                if f.done():   # finished right at the deadline: its answer still counts
                    alerts += take(f)
                elif f.running():   # started, but no answer within the deadline: that's down too
                    prev = dict(ws[m["id"]])
                    alerts += [(m["id"], prev, a) for a in
                               watch_step(m, ws[m["id"]], False, f"no answer within {WATCH_DEADLINE} s", None, now)]
                    WATCH_HUNG.append(m["id"])
                # never started (more due than workers, the first ones slow): nothing recorded — due next minute
        pool.shutdown(wait=False, cancel_futures=True)
    # 🔒 certificates of https pages: once a day each, only in a calm round (no alerts waiting to go out, plenty of
    # time left) and each with a hard time limit — up / down alerts always come first
    budget = 0 if alerts else 2
    for m in mons:
        st = ws.get(m["id"]) or {}
        if m.get("type") != "http" or not m.get("verify_tls", True) or not str(m.get("target", "")).startswith("https"):
            st.pop("cert_days", None)        # (no longer checked: no old figure shown)
            continue
        if budget <= 0 or st.get("status") != "up" or now - st.get("cert_checked", 0) < 86400 or \
                time.monotonic() - run_start > 25:
            continue
        budget -= 1
        st["cert_checked"] = now
        import concurrent.futures as cf
        cpool = cf.ThreadPoolExecutor(max_workers=1)
        level_before = st.get("cert_level")
        try:
            days = cpool.submit(cert_days_left, m["target"]).result(timeout=12)
            a = cert_alert(m["name"], m["target"], days, st)
            if days is None:
                st.pop("cert_days", None)      # (couldn't be read: no old figure shown)
        except Exception:  # noqa: BLE001 — (slow or broken: tried again tomorrow)
            a = None
            WATCH_HUNG.append(m["id"])         # (a stuck check: --watch leaves without waiting for it)
        finally:
            cpool.shutdown(wait=False)
        if a:
            alerts.append((m["id"], {**st, "_cert_before": level_before}, (a[0], a[1], False)))
        ws[m["id"]] = st
    for k in [k for k in ws if k not in {m["id"] for m in state.get("monitors", [])}]:
        ws.pop(k)
    for mid, bp in back_pending.items():
        st = ws.get(mid) or {}
        if st.get("status") == "up" and not any(a[0] == mid and a[2][2] for a in alerts):
            alerts.append((mid, dict(st), (bp[0], bp[1], True)))
    # saved first (alerts counted as sent), so a run stopped while sending never makes the next one send it all again
    _save_watch_state(ws)
    if alerts:
        # all at once, within what's left of the run (the unit may run 110 s): a slow channel can't hold up the rest
        import concurrent.futures as cf

        def send(title: str, text: str, ok: bool, rep: dict) -> list:
            return list(send_notifications(state, url_secrets_hidden(f"{title} ({socket.gethostname()})"),
                                           url_secrets_hidden(text), ok=ok, source="Uptime Monitor", report=rep) or [])
        spool = cf.ThreadPoolExecutor(max_workers=min(8, len(alerts)))
        sfuts = []
        for mid, prev, a in alerts:
            rep = {"sent": 0}   # filled in as each channel delivers — readable even while a slow one is still going
            sfuts.append((spool.submit(send, *a, rep), rep, mid, prev, a))
        cf.wait([f for f, *_ in sfuts], timeout=max(5.0, 100 - (time.monotonic() - run_start)))
        for f, rep, mid, prev, (title, text, ok) in sfuts:
            if f.done() and not f.exception():
                lost = bool(f.result()) and not rep["sent"]
            else:
                # still going (or it broke): delivered if any channel already had it — retrying would send the same
                # alert again on those every minute while the slow one keeps timing out
                lost = not rep["sent"]
                if not f.done():
                    WATCH_HUNG.append(mid)   # still sending: --watch leaves without waiting for it
            if not lost:
                continue
            st = ws.get(mid, {})
            if "_cert_before" in prev:      # a certificate warning that reached nobody: that step again next round
                if prev["_cert_before"] is None:
                    st.pop("cert_level", None)
                else:
                    st["cert_level"] = prev["_cert_before"]
                st.pop("cert_checked", None)
                continue
            if ok:      # "is back" reached nobody: try it again next run
                st["back_pending"] = [title, text]
            else:       # "is down" / "still down" reached nobody: not marked as sent, so the next run tries again
                for k in ("alerted", "last_alert"):
                    if k in prev:
                        st[k] = prev[k]
                    else:
                        st.pop(k, None)
        spool.shutdown(wait=False, cancel_futures=True)
        _save_watch_state(ws)
    return 0



def watch_exec(py: str) -> str:
    """The every-minute command. Run as a plain script, Python compiles all of backupmanager again every time (about
    a second of CPU, every minute, all day); loaded like this it keeps the compiled copy in __pycache__."""
    b = str(CFGBAK_JOB_BIN)
    code = (f"import sys; sys.path[0] = {os.path.dirname(b)!r}; import importlib.util as u; "
            f"sys.argv = [{b!r}, '--watch']; "
            f"s = u.spec_from_file_location('__main__', {b!r}); m = u.module_from_spec(s); "
            "sys.modules['__main__'] = m; s.loader.exec_module(m)")
    return f'{py} -c "{code}"'



def install_watch_timer(state: dict) -> tuple[bool, str]:
    on = any(m.get("enabled", True) for m in state.get("monitors", []))
    if not on:
        run_systemctl_user("disable", "--now", f"{WATCH_UNIT}.timer")
        (SYSTEMD_USER_DIR / f"{WATCH_UNIT}.timer").unlink(missing_ok=True)
        run_systemctl_user("daemon-reload")
        return True, "No monitors switched on — the checks are off."
    ok, err = install_job_script_copy()
    if not ok:
        return False, err
    py = app_python()
    SYSTEMD_USER_DIR.mkdir(parents=True, exist_ok=True)
    put_file(SYSTEMD_USER_DIR / f"{WATCH_UNIT}.service",
        "[Unit]\nDescription=backupmanager: uptime monitor (containers, VMs, services, hosts, web pages)\n\n"
        f"[Service]\nType=oneshot\nExecStart={watch_exec(py)}\nTimeoutStartSec=110\n", None)
    put_file(SYSTEMD_USER_DIR / f"{WATCH_UNIT}.timer",
        "[Unit]\nDescription=backupmanager uptime monitor — every minute\n\n[Timer]\nOnBootSec=1min\n"
        "OnUnitActiveSec=1min\nAccuracySec=5s\n\n[Install]\nWantedBy=timers.target\n", None)
    run_systemctl_user("daemon-reload")
    ok, out = run_systemctl_user("enable", "--now", f"{WATCH_UNIT}.timer")
    return ok, ("Checks run every minute." if ok else f"The timer couldn't be switched on: {out.strip()[-200:]}")



def discover_watchables(have: set) -> list[tuple[str, str, str]]:
    """Containers and VMs on this computer that aren't watched yet: (type, name, cli)."""
    found = []
    for cli in ("docker", "podman"):
        if shutil.which(cli):
            rc, out = _run_quiet([cli, "ps", "-a", "--format", "{{.Names}}"], timeout=20)
            found += [("container", n, cli) for n in out.split() if rc == 0 and ("container", n) not in have]
    if shutil.which("virsh"):
        rc, out = _run_quiet(["virsh", "-c", "qemu:///system", "list", "--all", "--name"], timeout=20)
        found += [("vm", n, "") for n in map(str.strip, out.splitlines()) if n and rc == 0 and ("vm", n) not in have]
    return found



STATUS_KEY = CONFIG_DIR / "status-web.key"



STATUS_ACTION_KEY = CONFIG_DIR / "status-actions.key"



def status_password(new: bool = False, path: Path | None = None) -> str:
    path = path or STATUS_KEY
    if not new:
        try:
            k = path.read_text().strip()
            if k:
                return k
        except OSError:
            pass
    k = secrets.token_urlsafe(15) if path == STATUS_KEY else secrets.token_urlsafe(24)
    put_file(path, k + "\n")
    return k



def status_html(d: dict) -> str:
    import html as _h
    e = _h.escape
    col = {"up": "#2e9e5b", "down": "#d64545", "pending": "#d6a645"}
    when = lambda t: fmt_age((time.time() - t) / 86400) if t else "never"  # noqa: E731
    mrows = "".join(
        f"<tr><td><span class=dot style='background:{col.get(m['status'], '#888')}'></span>{e(m['status'])}</td>"
        f"<td>{e(m['name'])}</td><td>{e(m['type_label'])}</td>"
        f"<td>{'' if m['uptime'] is None else str(m['uptime']) + '%'}</td>"
        f"<td>{_fmt_dur(m['for_s']) if m['for_s'] is not None else ''}</td>"
        f"<td>{'' if not m.get('ms') else str(round(m['ms'])) + ' ms'}</td><td class=dim>{e(m['detail'])}</td></tr>"
        for m in d["monitors"]) or "<tr><td colspan=7 class=dim>No monitors.</td></tr>"
    brows = "".join(
        f"<tr><td>{e(b['flag'])}</td><td>{e(b['name'])}</td><td>{e(b['kind'])}</td><td>{e(b['schedule'])}</td>"
        f"<td>{e(when(b['last_success'])) if b['checked'] else 'not checked'}</td></tr>"
        for b in d["backups"]) or "<tr><td colspan=5 class=dim>No backup jobs.</td></tr>"
    head = ("✅ All good" if d["ok"] else
            f"⚠️ {d['monitors_down']} down · {d['backups_need_attention']} backup(s) need attention"
            + (f" · 🧐 {len(d.get('unusual_backups') or [])} unusual" if d.get("unusual_backups") else ""))
    brows += "".join(f"<tr><td>🧐</td><td>{e(u['name'])}</td><td colspan=3>unusual: {e('; '.join(u['why']))}</td></tr>"
                     for u in d.get("unusual_backups") or [])
    return f"""<!DOCTYPE html><html lang=en><head><meta charset=utf-8><meta http-equiv=refresh content=30>
<meta name=viewport content="width=device-width,initial-scale=1"><title>{e(d['host'])} — status</title><style>
body{{font:15px system-ui,sans-serif;margin:2rem auto;max-width:60rem;padding:0 1rem;color:#222;background:#fafafa}}
@media(prefers-color-scheme:dark){{body{{color:#ddd;background:#16181c}}td,th{{border-color:#333!important}}}}
table{{border-collapse:collapse;width:100%;margin:.5rem 0 2rem}}td,th{{text-align:left;padding:.4rem .6rem;
border-bottom:1px solid #ddd}}th{{font-size:.8rem;text-transform:uppercase;opacity:.6}}.dim{{opacity:.6}}
.dot{{display:inline-block;width:.7rem;height:.7rem;border-radius:50%;margin-right:.4rem}}h1{{margin-bottom:.2rem}}
</style></head><body><h1>{e(d['host'])}</h1><p>{e(head)} <span class=dim>· updated
{time.strftime('%H:%M:%S', time.localtime(d['time']))} · refreshes every 30 s · read-only</span></p>
<h2>🚦 Monitors</h2><table><tr><th>Status</th><th>Name</th><th>Type</th><th>Uptime</th><th>For</th><th>Response</th>
<th>Detail</th></tr>{mrows}</table><h2>🛟 Backups</h2><table><tr><th></th><th>Job</th><th>Tool</th><th>Schedule</th>
<th>Last success</th></tr>{brows}</table><p class=dim>backupmanager {e(d['version'])} · JSON: /api/status</p>
</body></html>"""



def make_status_server(bind: str, port: int, key: str, state_fn=None, action_key: str = ""):
    """The read-only status server (not started). / = the page, /api/status = JSON, /healthz = 'ok' (no password)."""
    import base64
    import hmac
    from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
    state_fn = state_fn or load_state
    cache: dict = {"t": 0.0, "d": None}
    recent: dict = {}
    lock = threading.Lock()

    def data() -> dict:
        with lock:
            # (monotonic: a clock put back must not freeze the page on its old answer)
            if cache["d"] is None or time.monotonic() - cache["t"] > 15:
                cache["d"], cache["t"] = status_data(state_fn()), time.monotonic()
            return cache["d"]

    class Handler(BaseHTTPRequestHandler):
        server_version, sys_version = "backupmanager-status", ""

        def log_message(self, *_a) -> None:
            pass

        def _send(self, code: int, body: str, ctype: str, extra: dict | None = None) -> None:
            b = body.encode()
            self.send_response(code)
            for k, v in {"Content-Type": ctype, "Content-Length": str(len(b)), "Cache-Control": "no-store",
                         "X-Content-Type-Options": "nosniff", "X-Frame-Options": "DENY", "Referrer-Policy": "no-referrer",
                         "Content-Security-Policy": "default-src 'none'; style-src 'unsafe-inline'",
                         **(extra or {})}.items():
                self.send_header(k, v)
            self.end_headers()
            self.wfile.write(b)

        def do_GET(self) -> None:  # noqa: N802
            path = self.path.split("?", 1)[0]
            if path == "/healthz":
                return self._send(200, "ok\n", "text/plain")
            auth, given = self.headers.get("Authorization", ""), ""
            try:
                if auth.startswith("Basic "):
                    given = base64.b64decode(auth[6:]).decode().partition(":")[2]
                elif auth.startswith("Bearer "):
                    given = auth[7:].strip()
            except Exception:  # noqa: BLE001
                given = ""
            if not given or not hmac.compare_digest(given.encode(), key.encode()):
                time.sleep(0.5)
                return self._send(401, "Password needed\n", "text/plain",
                                  {"WWW-Authenticate": 'Basic realm="backupmanager status"'})
            if path in ("/api/status", "/api/status.json"):
                return self._send(200, json.dumps(data(), indent=1), "application/json")
            if path in ("/", "/index.html"):
                return self._send(200, status_html(data()), "text/html; charset=utf-8")
            return self._send(404, "Not found\n", "text/plain")

        def do_POST(self) -> None:  # noqa: N802
            if self.path.split("?", 1)[0] != "/api/action":
                return self._send(404, "Not found\n", "text/plain")
            auth = self.headers.get("Authorization", "")
            given = auth[7:].strip() if auth.startswith("Bearer ") else ""
            if not action_key or not given or not hmac.compare_digest(given.encode(), action_key.encode()):
                time.sleep(0.5)
                return self._send(401, json.dumps({"error": "the actions token is needed"}), "application/json")
            try:
                n = int(self.headers.get("Content-Length") or 0)
                body = json.loads(self.rfile.read(min(n, 4096)) or b"{}") if n <= 4096 else None
            except (ValueError, OSError):
                body = None
            if not isinstance(body, dict):
                return self._send(400, json.dumps({"error": "send a small JSON object"}), "application/json")
            with lock:
                code, res = status_action(state_fn(), body, recent)
            return self._send(code, json.dumps(res, indent=1), "application/json")

    return ThreadingHTTPServer((bind, int(port)), Handler)



def run_status_web() -> int:
    cfg = status_cfg(load_state())
    try:
        srv = make_status_server(cfg["bind"], cfg["port"], status_password(),
                                 action_key=status_password(path=STATUS_ACTION_KEY) if cfg.get("actions") else "")
    except OSError as e:
        print(f"The status page can't listen on {cfg['bind']}:{cfg['port']}: {e}", file=sys.stderr)
        return 1
    print(f"Status page: http://{cfg['bind']}:{cfg['port']}/", flush=True)
    try:
        srv.serve_forever()
    except KeyboardInterrupt:
        pass
    return 0



def install_status_web(state: dict, wait: float = 1.5) -> tuple[bool, str]:
    cfg = status_cfg(state)
    svc = SYSTEMD_USER_DIR / f"{STATUS_UNIT}.service"
    if not cfg["enabled"]:
        if svc.exists():
            run_systemctl_user("disable", "--now", f"{STATUS_UNIT}.service")
            svc.unlink(missing_ok=True)
            run_systemctl_user("daemon-reload")
        return True, "The status web page is off."
    ok, err = install_job_script_copy()
    if not ok:
        return False, err
    status_password()
    py = app_python()
    SYSTEMD_USER_DIR.mkdir(parents=True, exist_ok=True)
    put_file(svc, "[Unit]\nDescription=backupmanager: status web page (read-only)\n\n"
                   f"[Service]\nExecStart={py} {CFGBAK_JOB_BIN} --status-web\nRestart=on-failure\nRestartSec=15\n"
                   "NoNewPrivileges=yes\n\n[Install]\nWantedBy=default.target\n", None)
    run_systemctl_user("daemon-reload")
    run_systemctl_user("enable", f"{STATUS_UNIT}.service")
    ok, out = run_systemctl_user("restart", f"{STATUS_UNIT}.service")
    time.sleep(wait)
    active = run_systemctl_user("is-active", f"{STATUS_UNIT}.service")[1].strip() == "active"
    if not (ok and active):
        why = _run_quiet(["journalctl", "--user", "-u", f"{STATUS_UNIT}.service", "-n", "3", "--no-pager", "-o", "cat"],
                         timeout=10)[1].strip()
        return False, f"It didn't start: {(why or out).strip()[-300:]}"
    return True, f"Running on {cfg['bind']}:{cfg['port']}."



def container_ports() -> dict[int, str]:
    """Host ports published by containers — stopped ones too (they take the port when they start)."""
    out: dict[int, str] = {}
    for cli in ("docker", "podman"):
        if not shutil.which(cli):
            continue
        rc, ids = _run_quiet([cli, "ps", "-aq"], timeout=20)
        if rc != 0 or not ids.split():
            continue
        rc, txt = _run_quiet([cli, "inspect", "-f", "{{.Name}}|{{.State.Status}}|{{json .HostConfig.PortBindings}}",
                              *ids.split()[:300]], timeout=30)
        for line in txt.splitlines():
            name, _x, rest = line.partition("|")
            status, _y, js = rest.partition("|")
            try:
                pb = json.loads(js) or {}
            except ValueError:
                continue
            for binds in pb.values():
                for b in binds or []:
                    hp = str((b or {}).get("HostPort") or "")
                    if hp.isdecimal():
                        out.setdefault(int(hp), f"container {name.lstrip('/')}" + (
                            "" if status == "running" else f" ({status} — it takes this port when it starts)"))
    return out



def status_web_running(state: dict) -> bool:
    return (SYSTEMD_USER_DIR / f"{STATUS_UNIT}.service").exists() and \
        run_systemctl_user("is-active", f"{STATUS_UNIT}.service")[1].strip() == "active"



def port_problem(state: dict, port: int, bind: str = "0.0.0.0", used: dict | None = None) -> str | None:
    """Why this port can't be used for the status page (None = free)."""
    if not 1024 <= port <= 65535:
        return "Pick a port from 1024 to 65535."
    used = {**container_ports(), **listening_ports()} if used is None else used
    ours = lambda: status_cfg(state)["port"] == port and status_web_running(state)  # noqa: E731
    if port in used:
        return None if ours() else f"Port {port} is taken: {used[port]}."
    try:
        with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as so:
            so.bind((bind, port))
    except OSError as e:
        return None if ours() else f"Port {port} can't be used: {e.strerror or e}."
    return None



def suggest_port(state: dict, start: int = 8787, used: dict | None = None) -> int:
    used = {**container_ports(), **listening_ports()} if used is None else used
    for p in list(range(start, 8999)) + list(range(18787, 18999)):
        if p not in POPULAR_PORTS and p not in used and not port_problem(state, p, "0.0.0.0", used):
            return p
    return start



def status_action(state: dict, body: dict, recent: dict) -> tuple[int, dict]:
    """🔧 What n8n & co may ask for (status page › actions, opt-in): report, check a monitor, start a backup."""
    cfg = status_cfg(state)
    if not cfg.get("actions"):
        return 403, {"error": "actions are switched off"}
    a = str(body.get("action") or "")
    target = str(body.get("job") or body.get("monitor") or "")
    now, k = time.monotonic(), f"{a}:{target}"    # (counts since start-up: a clock change must not matter)
    if k in recent and now - recent[k] < (120 if a == "backup" else 15):
        return 429, {"error": "too soon — the same action was just asked for"}
    if a == "report" and cfg.get("act_report"):
        recent[k] = now
        text, bad = everything_report(state)
        if body.get("send"):
            send_notifications(state, f"📄 Health report — {socket.gethostname()}", text, ok=not bad,
                               source="Health report")
        return 200, {"ok": not bad, "need_attention": bad, "text": text}
    if a == "check" and cfg.get("act_check"):
        m = next((x for x in state.get("monitors", []) if x["name"] == target), None)
        if not m:
            return 404, {"error": f"no monitor called {target!r}"}
        recent[k] = now
        up, detail, ms = watch_check(m)
        return 200, {"monitor": m["name"], "up": up, "detail": detail, "ms": ms}
    if a == "backup":
        hit = next(((kd, j) for kd, j in health_jobs(state) if (j.get("plan_id") or j["name"]) == target), None)
        if not hit or f"{hit[0]}:{hit[1]['name']}" not in (cfg.get("act_backup") or []):
            return 403, {"error": f"starting {target!r} isn't allowed (status page settings)"}
        kd, j = hit
        if kd not in ("restic", "borg", "kopia", "tar"):
            return 403, {"error": "only your own restic / borg / kopia / tar jobs can be started this way"}
        recent[k] = now
        unit = f"{backup_unit_base(kd, j['name'])}.service"
        ok, out = run_systemctl_user("start", "--no-block", unit)
        log_activity("Status page", f"n8n / API started {target}", "ok" if ok else out.strip()[-200:])
        return (202, {"started": unit}) if ok else (500, {"error": out.strip()[-300:]})
    return 403, {"error": "that action isn't allowed"}

class _ModuleAppMethods:     # (methods of BackupManagerApp — copied onto it when the module loads)
    # ----- 🚦 Uptime Monitor -----
    def _up_refresh(self) -> None:
        mons = self.state.get("monitors", [])
        ws = load_watch_state()
        self.up_items = mons
        try:
            t = self.query_one("#up-table", DataTable)
        except Exception:
            return
        t.clear()
        now = time.time()
        down = waiting = paused = 0
        for m in mons:
            st = ws.get(m["id"], {})
            s = st.get("status", "")
            icon = "⏸" if not m.get("enabled", True) else {"up": "🟢", "down": "🔴", "pending": "🟡"}.get(s, "⚪")
            on = m.get("enabled", True)
            paused += not on
            down += on and s == "down"
            waiting += on and s not in ("up", "down")
            since = st.get("up_since") or st.get("down_since")
            hist = st.get("hist", "")
            upt = f"{100 * hist.count('1') / len(hist):.1f}%" if hist else "—"
            t.add_row(icon, m["name"], WATCH_TYPES.get(m["type"], m["type"]).split(" ", 1)[1], m["target"][:48],
                      _fmt_dur(max(0, now - since)) if since else "—", upt,
                      (f"{st['ms']:.0f} ms · " if st.get("ms") else "") + (st.get("detail") or "not checked yet")[:50])
        if not mons:
            t.add_row("", "Nothing watched yet — ➕ Add a Monitor or 🔍 Find Containers & VMs", "", "", "", "", "")
        tm = run_systemctl_user("is-active", f"{WATCH_UNIT}.timer")[1].strip() == "active"
        try:
            self.query_one("#up-summary", Label).update(
                f"{len(mons)} monitor(s)" + (f" — 🔴 {down} down" if down else " — all up" if len(mons) > waiting + paused and not waiting else "") +
                (f" · {waiting} not sure yet" if waiting else "") + (f" · {paused} paused" if paused else "") +
                ("   ·   checks every minute ✅" if tm else ("   ·   ⚠️ the background checks aren't running "
                                                            "(▶ Start Checking)" if mons else "")))
        except Exception:
            pass

    def _up_form(self, m: dict | None = None, preset: dict | None = None) -> None:
        cur = {**{"type": "http", "name": "", "target": "", "grace_min": 2, "repeat_h": 6, "every_min": 1,
                  "keyword": "", "codes": "200-399", "verify_tls": True, "cli": "", "scope": "system"},
               **(preset or {}), **(m or {})}
        fields = [
            {"kind": "select", "id": "type", "label": "What to watch:", "value": cur["type"],
             "options": [(v, k) for k, v in WATCH_TYPES.items()]},
            {"kind": "input", "id": "name", "label": "Name (shown in alerts):", "value": cur["name"]},
            {"kind": "input", "id": "target", "label": "Container / VM / service name, IP or host, host:port, or URL:",
             "value": cur["target"]},
            {"kind": "input", "id": "grace", "label": "Alert when it's been down for (minutes, 0 = at once):",
             "value": str(cur["grace_min"])},
            {"kind": "input", "id": "repeat", "label": "Remind me every (hours) while it stays down (0 = once):",
             "value": str(cur["repeat_h"])},
            {"kind": "input", "id": "every", "label": "Check every (minutes):", "value": str(cur["every_min"])},
            {"kind": "note", "value": "[dim]Web pages:[/dim]"},
            {"kind": "input", "id": "codes", "label": "   OK status codes:", "value": cur["codes"]},
            {"kind": "input", "id": "keyword", "label": "   …and the page must contain (optional):", "value": cur["keyword"]},
            {"kind": "checkbox", "id": "tls", "value": bool(cur["verify_tls"]),
             "label": "   Check the HTTPS certificate (untick for self-signed ones)"},
            {"kind": "note", "value": "[dim]Containers use docker or podman as you (you need to be in the docker group); "
                                      "VMs use virsh (the libvirt group). Alerts go to 🔔 Notifications.[/dim]"},
        ]

        def validate(v: dict) -> str | None:
            if not v["name"].strip() or not v["target"].strip():
                return "Give it a name and what to watch."
            for k in ("grace", "repeat", "every"):
                if not re.match(r"^\d+(\.\d+)?$", v[k].strip()):
                    return "Minutes and hours are numbers."
            if v["type"] == "http" and not v["target"].strip().startswith(("http://", "https://")):
                return "A web page starts with http:// or https://"
            if v["type"] == "tcp" and not re.match(r"^.+:\d+$", v["target"].strip()):
                return "host:port, e.g. 192.168.1.10:22"
            if v["codes"].strip() and not valid_status_codes(v["codes"]):
                return "OK status codes: numbers and ranges, like 200-399 or 200,301,302."
            return None

        def go(v: dict | None) -> None:
            if not v:
                return
            # starts from the monitor as it was: what the form doesn't show (podman vs docker, user scope, …) stays
            new = {**(m or {}), "id": (m or {}).get("id") or secrets.token_hex(4), "type": v["type"],
                   "name": v["name"].strip(),
                   "target": v["target"].strip(), "grace_min": float(v["grace"]), "repeat_h": float(v["repeat"]),
                   "every_min": max(1, int(float(v["every"]))), "codes": v["codes"].strip() or "200-399",
                   "keyword": v["keyword"].strip(), "verify_tls": bool(v["tls"]), "enabled": (m or {}).get("enabled", True)}
            mons = self.state.setdefault("monitors", [])
            if m:
                mons[mons.index(m)] = new
            else:
                mons.append(new)
            save_state(self.state)
            ok, msg = install_watch_timer(self.state)
            log_activity("Uptime", f"Monitor {'changed' if m else 'added'}: {new['name']} ({new['target']})", msg)
            self._up_refresh()
            self._up_check_now([new])
        self.push_screen(FormModal("🚦 Watch something" if not m else f"✏️ {m['name']}", fields, "Save", "success",
                                   validate), go)

    def _up_check_now(self, mons: list[dict] | None = None) -> None:
        mons = mons if mons is not None else [m for m in self.state.get("monitors", []) if m.get("enabled", True)]
        self.set_status(f"🚦 Checking {len(mons)} monitor(s)…")

        def w() -> None:
            now = time.time()
            results = [(m, *watch_check(m)) for m in mons]
            # read the state only now, right before writing it back: the timer's own run may have saved alerts,
            # rollbacks or a pending "is back" while these checks ran — those must not be overwritten
            ws = load_watch_state()
            for m, up, detail, ms in results:
                st = ws.setdefault(m["id"], {})
                st["last_check"], st["detail"], st["ms"] = now, detail, ms
                if up:
                    if st.get("status") != "down":   # (a monitor that's down stays down until the background
                        st["status"] = "up"         # check says it's back — and its down time keeps counting)
                        st.setdefault("up_since", now)
                        st.pop("down_since", None)
                elif st.get("status") not in ("down",):
                    st["status"] = "pending"
                    st.setdefault("down_since", now)
                    st.pop("up_since", None)
            _save_watch_state(ws)
            self.call_from_thread(self._up_refresh)
            self.call_from_thread(self.set_status, "🚦 Checked. (Alerts come from the background checks, after the "
                                                   "grace time.)")
        self.run_worker(w, thread=True, group="uptime")

    def _up_discover(self) -> None:
        have = {(m["type"], m["target"]) for m in self.state.get("monitors", [])}
        found = discover_watchables(have)
        if not found:
            self._result("🔍 Find containers & VMs", True, "Nothing new found (or docker / podman / virsh can't be asked "
                         "as you — then add them by name).")
            return
        fields = [{"kind": "note", "value": "Tick what to watch. Alerts after the grace time below; change each one "
                                            "later with ✏️ Edit."},
                  {"kind": "input", "id": "grace", "label": "Alert when down for (minutes):", "value": "3"}] + \
            [{"kind": "checkbox", "id": f"f{i}", "value": True,
              "label": f"{'🐳' if t == 'container' else '🖥'} {n}" + (f"  ({cli})" if cli else "")}
             for i, (t, n, cli) in enumerate(found)]

        def go(v: dict | None) -> None:
            if not v:
                return
            g = float(v["grace"]) if re.match(r"^\d+(\.\d+)?$", v["grace"].strip()) else 3
            add = [{"id": secrets.token_hex(4), "type": t, "name": n, "target": n, "cli": cli, "grace_min": g,
                    "repeat_h": 6, "every_min": 1, "enabled": True}
                   for i, (t, n, cli) in enumerate(found) if v.get(f"f{i}")]
            self.state.setdefault("monitors", []).extend(add)
            save_state(self.state)
            ok, msg = install_watch_timer(self.state)
            log_activity("Uptime", f"Watching {len(add)} container(s) / VM(s)", msg)
            self._up_refresh()
            self._up_check_now(add)
        self.push_screen(FormModal("🔍 Watch these containers & VMs", fields, "Watch them", "success"), go)

    def _up_row_menu(self) -> list:
        m = self._table_row("up-table", getattr(self, "up_items", []))
        if not m:
            return []

        def toggle() -> None:
            m["enabled"] = not m.get("enabled", True)
            save_state(self.state)
            install_watch_timer(self.state)
            self._up_refresh()

        def remove() -> None:
            self.state["monitors"] = [x for x in self.state.get("monitors", []) if x is not m]
            save_state(self.state)
            install_watch_timer(self.state)
            log_activity("Uptime", f"Monitor removed: {m['name']}")
            self._up_refresh()

        def history() -> None:
            st = load_watch_state().get(m["id"], {})
            h = st.get("hist", "")
            bars = "".join("█" if c == "1" else "▁" for c in h[-120:])
            self._show_text(f"🚦 {m['name']}", f"{m['target']}\nLast {len(h)} checks (newest right; █ up, ▁ down):\n"
                            f"{bars or '—'}\n\nUptime: {100 * h.count('1') / len(h):.2f}%\n" if h else "Not checked yet.")
        return [("▶ Check it now", lambda: self._up_check_now([m])), ("✏️ Edit…", lambda: self._up_form(m)),
                ("📈 Its last checks", history),
                (("▶ Resume watching" if not m.get("enabled", True) else "⏸ Pause (e.g. during maintenance)"), toggle),
                ("🗑 Remove", lambda: self._confirm(f"Stop watching {m['name']}?", "Its history goes too.", "Remove",
                                                    remove, variant="warning"))]

    def _up_switches(self) -> None:
        """✅ Switch the health checks of every monitor and backup job on or off — and watch new containers / VMs."""
        mons = self.state.get("monitors", [])
        jobs = health_jobs(self.state)
        found = discover_watchables({(m["type"], m["target"]) for m in mons})
        groups = [("container", "🐳 Containers"), ("vm", "🖥 Virtual machines"), ("service", "⚙️ Services"),
                  ("ping", "📶 Hosts"), ("tcp", "🔌 Ports"), ("http", "🌐 Web pages")]
        fields = [{"kind": "note", "value": "Ticked = checked. Unticked monitors are paused (no checks, no alerts — "
                                            "e.g. during maintenance); unticked backup jobs are left out of the "
                                            "overdue alerts, the health report and the status page (a job's own "
                                            "failure message still comes)."},
                  {"kind": "select", "id": "all", "label": "Quick:", "value": "ticks",
                   "options": [("Use the ticks below", "ticks"), ("Switch everything on", "on"),
                               ("Pause every monitor (maintenance)", "pause"), ("Switch everything off", "off")]}]
        for t, label in groups:
            ms = [(i, m) for i, m in enumerate(mons) if m["type"] == t]
            fs = [(i, f) for i, f in enumerate(found) if f[0] == t]
            if not ms and not fs:
                continue
            fields.append({"kind": "note", "value": f"[bold]{label}[/bold]"})
            fields += [{"kind": "checkbox", "id": f"m{i}", "value": m.get("enabled", True),
                        "label": f"{m['name']}" + (f"  ({m['target']})" if m["target"] != m["name"] else "")}
                       for i, m in ms]
            fields += [{"kind": "checkbox", "id": f"n{i}", "value": False,
                        "label": f"{n}  [dim](not watched yet — tick to watch)[/dim]"} for i, (_t, n, _c) in fs]
        if jobs:
            fields.append({"kind": "note", "value": "[bold]🛟 Backup jobs[/bold]"})
            fields += [{"kind": "checkbox", "id": f"j{i}", "value": not j.get("health_off"),
                        "label": f"{j.get('plan_id') or j['name']}  [dim]({'restic (Backrest)' if k == 'backrest' else k})[/dim]"}
                       for i, (k, j) in enumerate(jobs)]
        if len(fields) == 2:
            self._result("✅ What's checked", True, "Nothing to check yet — add a monitor or a backup job first.")
            return

        def go(v: dict | None) -> None:
            if not v:
                return
            mode = v.get("all", "ticks")
            for i, m in enumerate(mons):
                m["enabled"] = {"on": True, "pause": False, "off": False}.get(mode, bool(v.get(f"m{i}")))
            for i, (_k, j) in enumerate(jobs):
                if {"on": True, "pause": not j.get("health_off"), "off": False}.get(mode, bool(v.get(f"j{i}"))):
                    j.pop("health_off", None)
                else:
                    j["health_off"] = True
            add = [{"id": secrets.token_hex(4), "type": t, "name": n, "target": n, "cli": cli, "grace_min": 3,
                    "repeat_h": 6, "every_min": 1, "enabled": True}
                   for i, (t, n, cli) in enumerate(found) if v.get(f"n{i}") or mode == "on"]
            mons.extend(add)
            self.state["monitors"] = mons
            save_state(self.state)
            ok, msg = install_watch_timer(self.state)
            on_m = sum(m.get("enabled", True) for m in mons)
            on_j = sum(not j.get("health_off") for _k, j in jobs)
            log_activity("Uptime", f"Health checks: {on_m}/{len(mons)} monitors, {on_j}/{len(jobs)} backup jobs", msg)
            self._up_refresh()
            if add:
                self._up_check_now(add)
            self.set_status(f"✅ Checking {on_m} of {len(mons)} monitor(s) and {on_j} of {len(jobs)} backup job(s). "
                            + msg)
        self.push_screen(FormModal("✅ What's checked", fields, "Save", "success"), go)

    def _up_report(self) -> None:
        """📄 One health report of everything — read it, save it or send it."""
        def make(then) -> None:
            self.set_status("📄 Putting the health report together…")

            def w() -> None:
                text, bad = everything_report(self.state)
                self.call_from_thread(then, text, bad)
            self.run_worker(w, thread=True, group="report")

        def show(text: str, bad: int) -> None:
            self.set_status("")
            self._show_text("📄 Health report" + (f" — {bad} need attention" if bad else " — all good"), text)

        def save(text: str, _bad: int) -> None:
            p = HOME / f"backupmanager-health-{time.strftime('%Y-%m-%d-%H%M')}.txt"
            fd = os.open(p, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
            with os.fdopen(fd, "w") as fh:
                fh.write(text)
            self._result("📄 Health report", True, f"Saved: {p}\n\n{text[:1500]}")

        def send(text: str, bad: int) -> None:
            def w() -> None:
                errs = send_notifications(self.state, f"📄 Health report — {socket.gethostname()}" +
                                          (f" ({bad} need attention)" if bad else ""), text, ok=not bad,
                                          source="Health report")
                self.call_from_thread(self._result, "📄 Health report", not errs,
                                      "Sent." if not errs else "Not everywhere:\n" + "\n".join(errs))
            self.run_worker(w, thread=True, group="report-send")
        self._menu_fns("📄 Health report — monitors, backups, space", [
            ("👀 Show it", lambda: make(show)), ("💾 Save it to a file in your home folder", lambda: make(save)),
            ("📨 Send it now (🔔 Notifications)", lambda: make(send)),
            ("🗓 Send it every week… (🔔 Notifications › Weekly summary)", lambda: self._switch_to_view("view-notify"))])

    def _up_web(self) -> None:
        """🌐 The opt-in status web page."""
        cfg = status_cfg(self.state)
        used = {**container_ports(), **listening_ports()}
        mine = status_web_running(self.state)
        if mine:
            used.pop(cfg["port"], None)
        port0 = cfg["port"] if (self.state.get("status_web") and (mine or cfg["port"] not in used)) else \
            suggest_port(self.state, used=used)
        taken = ", ".join(f"{p} ({w.split(' (')[0]})" for p, w in sorted(used.items())[:24]) or "none found"
        jobs = [(k, j) for k, j in health_jobs(self.state) if k in ("restic", "borg", "kopia", "tar")]
        fields = [
            {"kind": "note", "value": "A read-only page with every monitor and backup and how it's doing — like Uptime "
                                      "Kuma's status page — plus the same as JSON at /api/status (for n8n, Home "
                                      "Assistant, Homepage, Grafana…). Nothing can be changed from it. It's off "
                                      "unless you switch it on here."},
            {"kind": "checkbox", "id": "enabled", "value": cfg["enabled"], "label": "🌐 Switch the status web page on"},
            {"kind": "select", "id": "bind", "label": "Who can open it:", "value": cfg["bind"],
             "options": [("Only this computer (127.0.0.1) — from elsewhere: ssh -L 8787:localhost:8787 this-computer",
                          "127.0.0.1"), ("Every device on my network (0.0.0.0)", "0.0.0.0")]},
            {"kind": "input", "id": "port", "label": f"Port (free, suggested: {port0}):", "value": str(port0)},
            {"kind": "note", "value": f"[dim]In use on this computer (and by containers, running or not): {taken}"
                                      + (" …" if len(used) > 24 else "") + ". A taken port is refused.[/dim]"},
            {"kind": "checkbox", "id": "show_targets", "value": cfg["show_targets"],
             "label": "Show what each monitor points at (addresses, URLs) — off: names and status only"},
            {"kind": "checkbox", "id": "new_pw", "value": False,
             "label": "🔑 Make a new password (the old one stops working)"},
            {"kind": "note", "value": "[bold]🔧 Let n8n & co start things[/bold] (advanced, off) — POST /api/action "
                                      "with its own token (separate from the page password). Only what you tick."},
            {"kind": "checkbox", "id": "actions", "value": bool(cfg.get("actions")),
             "label": "Allow actions"},
            {"kind": "checkbox", "id": "act_report", "value": bool(cfg.get("act_report", True)),
             "label": "   📄 make / send the health report"},
            {"kind": "checkbox", "id": "act_check", "value": bool(cfg.get("act_check", True)),
             "label": "   🚦 check a monitor now"},
        ] + [{"kind": "checkbox", "id": f"ab{i}", "value": f"{k}:{j['name']}" in (cfg.get("act_backup") or []),
              "label": f"   ▶ start a backup: {j['name']} ({k})"} for i, (k, j) in enumerate(jobs)] + [
            {"kind": "checkbox", "id": "new_akey", "value": False,
             "label": "🔑 Make a new actions token (the old one stops working)"},
            {"kind": "note", "value": "[dim]It always asks for a password (shown after you save). It's plain http: "
                                      "keep it on your own network, never forward it to the internet — put it behind "
                                      "a reverse proxy with HTTPS if you need that. Your firewall isn't touched: if "
                                      "one blocks the port, opening it is up to you.[/dim]"},
        ]

        def validate(v: dict) -> str | None:
            if not v["port"].strip().isdecimal():
                return "The port is a number from 1024 to 65535."
            if v["actions"] and not v["enabled"]:
                return "Actions go through the status page — switch it on too."
            if v["enabled"]:
                why = port_problem(self.state, int(v["port"]), v["bind"], used)
                if why:
                    return why + f" Free and suggested: {suggest_port(self.state, used=used)}."
            return None

        def apply(v: dict) -> None:
            self.state["status_web"] = {
                "enabled": bool(v["enabled"]), "bind": v["bind"], "port": int(v["port"]),
                "show_targets": bool(v["show_targets"]), "actions": bool(v["actions"]),
                "act_report": bool(v["act_report"]), "act_check": bool(v["act_check"]),
                "act_backup": [f"{k}:{j['name']}" for i, (k, j) in enumerate(jobs) if v.get(f"ab{i}")]}
            save_state(self.state)
            pw = status_password(new=bool(v.get("new_pw"))) if v["enabled"] or v.get("new_pw") else ""
            akey = status_password(new=bool(v.get("new_akey")), path=STATUS_ACTION_KEY) if v["actions"] else ""
            self.set_status("🌐 Starting the status page…" if v["enabled"] else "🌐 Switching the status page off…")

            def w() -> None:
                ok, msg = install_status_web(self.state)
                log_activity("Status page", "on" if v["enabled"] else "off", msg)
                if not v["enabled"]:
                    self.call_from_thread(self._result, "🌐 Status web page", ok, msg)
                    return
                port = int(v["port"])
                hosts = ["localhost"]
                if v["bind"] == "0.0.0.0":
                    rc, out = _run_quiet(["hostname", "-I"], timeout=5)
                    hosts += [a for a in out.split() if ":" not in a][:3] if rc == 0 else [socket.gethostname()]
                urls = "\n".join(f"   http://{h}:{port}/" for h in hosts)
                linger = "" if linger_enabled() else (
                    "\n\nℹ️ Like the uptime checks, it runs while you're logged in. On a server, keep it running "
                    "with:  sudo loginctl enable-linger $USER")
                self.call_from_thread(
                    self._result, "🌐 Status web page", ok,
                    (f"{msg}\n\nOpen:\n{urls}\nUser: anything (e.g. status)   Password: {pw}\n\n"
                     f"JSON for n8n & co:\n   curl -u status:{pw} http://localhost:{port}/api/status\n"
                     f"   (or the header  Authorization: Bearer {pw})\n"
                     f"The password is kept in {STATUS_KEY} (only you can read it)."
                     + (f"\n\n🔧 Actions token: {akey}\n   curl -X POST -H 'Authorization: Bearer {akey}' "
                        f"-d '{{\"action\":\"report\"}}' http://localhost:{port}/api/action\n"
                        "   actions: report (\"send\": true to also send it) · check (\"monitor\": name) · backup "
                        "(\"job\": name)\n"
                        f"   kept in {STATUS_ACTION_KEY}" if akey else "") + linger) if ok else msg)
            self.run_worker(w, thread=True, group="status-web")

        def go(v: dict | None) -> None:
            if not v:
                return
            if v["actions"] and not cfg.get("actions"):
                self._confirm("🔧 Let other programs start things?",
                              "Anything that has the actions token can then make reports, check monitors and start "
                              "the backups you ticked — nothing else: no commands, no settings, no deleting. Keep the "
                              "token like a password; every action is written to 📜 Activity. A backup can be asked "
                              "for at most every 2 minutes.", "Allow them", lambda: go2(v), variant="warning")
            else:
                go2(v)

        def go2(v: dict) -> None:
            if v["enabled"] and v["bind"] == "0.0.0.0" and cfg["bind"] != "0.0.0.0":
                self._confirm("🌐 Open it to your whole network?",
                              "Every device on your network can then reach the page and try the password, and it "
                              "names your containers, VMs and backups. The connection isn't encrypted (http), so "
                              "someone on the same network could read the password on its way. Fine on a home "
                              "network you trust; on a shared one choose 'Only this computer' and use ssh -L.\n\n"
                              "Your firewall isn't changed.", "Open it to my network", lambda: apply(v),
                              variant="warning")
            else:
                apply(v)
        self.push_screen(FormModal("🌐 Status web page", fields, "Save", "success", validate), go)

_attach_app_methods(_ModuleAppMethods)
