# --- 🔔 ALERT CORE: sending alerts, check-ins and the 📮 outbox ---
# The same code runs inside backupmanager and as a plain helper of its own, bm-alert.py (written from the
# lines between the markers below into ~/.config/backupmanager/bin/): your jobs' alerts and root jobs'
# notes keep arriving even without backupmanager. Standard Python only — nothing here may use the app.
# >>> alert core
def channel_slug(name: str) -> str:
    """A channel's name: lower case letters, digits, - and _ (it's also its file name)."""
    return re.sub(r"[^a-z0-9_-]+", "-", (name or "").strip().lower().lstrip("#")).strip("-_")[:40]


def discord_channels(state: dict | None = None) -> list[str]:
    st = state if state is not None else _NOTIFY_STATE
    return [c for c in (st.get("notify") or {}).get("channels") or [] if c]


def default_channel(state: dict | None = None) -> str:
    st = state if state is not None else _NOTIFY_STATE
    d = (st.get("notify") or {}).get("default_channel", "")
    return d if d in discord_channels(st) else ""


def channel_file(name: str) -> Path:
    return DISCORD_CHANNELS_DIR / f"{channel_slug(name)}.url"


def channel_url(name: str) -> str:
    try:
        return channel_file(name).read_text().strip() if name else ""
    except OSError:
        return ""


def job_channel(state: dict, job: dict) -> str:
    """The Discord channel a job sends to ('' = none): its own pick, else the default. 'off' = no alerts."""
    a = (job.get("alert") or "").strip()
    if a == "off":
        return ""
    if a and a in discord_channels(state):
        return a
    return default_channel(state)


def job_webhook(state: dict, job: dict) -> str:
    """The webhook URL a job's alerts go to right now (for alerts sent from Python)."""
    return channel_url(job_channel(state, job))


def default_webhook(state: dict | None = None) -> str:
    return channel_url(default_channel(state))


def job_extras(state: dict, job: dict) -> bool:
    """Does this job also send to email / ntfy / Gotify / Apprise / the JSON webhook?"""
    return (job.get("alert") or "") != "off" and job.get("alert_extras", True) is not False


def notify_cfg(state: dict) -> dict:
    return {**NOTIFY_DEFAULTS, **(state.get("notify") or {})}


# Every alert says which part of backupmanager sent it: Discord shows it as the sender name ("backupmanager · Sync")
# plus a header line (job and computer); email / ntfy / Gotify put it in front of the subject.


def smtp_host_is_local(host) -> bool:
    """A mail relay on this computer (localhost, any 127.x, ::1): a login to it never crosses the network."""
    h = str(host or "").strip().lower().strip("[]")
    return h in ("localhost", "localhost.localdomain", "::1") or h.startswith("127.")


def notify_secrets() -> dict:
    try:
        return json.loads(NOTIFY_SECRETS.read_text())
    except (OSError, ValueError):
        return {}


def _fit_embed(e: dict) -> dict:
    """An embed within Discord's limits (it refuses the whole message otherwise — the alert would be lost)."""
    e["title"] = str(e.get("title") or "")[:256]
    if "description" in e:
        e["description"] = str(e["description"])[:4000]
    e["fields"] = [dict(f, name=str(f.get("name") or "-")[:256], value=str(f.get("value") or "-")[:1000])
                   for f in (e.get("fields") or [])[:25]]
    over = len(json.dumps(e, ensure_ascii=False)) - 5800
    if over > 0 and e.get("description"):
        e["description"] = e["description"][:max(200, len(e["description"]) - over)]
    for f in e["fields"][::-1]:
        if len(json.dumps(e, ensure_ascii=False)) <= 5800:
            break
        f["value"] = f["value"][:200]
    return e


def tag_payload(payload: dict, source: str, detail: str = "") -> dict:
    payload["username"] = ("backupmanager · " + source)[:80]
    for e in payload.get("embeds") or []:
        e["author"] = {"name": (source + (" · " + detail if detail else ""))[:250]}
        _fit_embed(e)
    return payload


def checkin_send(mode: str, source: str, name: str, test: bool = False) -> bool:
    """Called for every job message (--notify): success → ok, failure → fail. Never raises. With test: did the service take it?"""
    if not CHECKIN_BIN.exists() or mode not in ("ok", "fail", "start"):
        return False
    try:
        if CHECKIN_BIN.stat().st_mode & 0o077:   # (made before .104: readable by everyone — it holds the ping key)
            os.chmod(CHECKIN_BIN, 0o700)
    except OSError:
        pass
    try:
        return subprocess.run(["bash", str(CHECKIN_BIN), mode, source or "job", name or ""], capture_output=True, timeout=45,
                              env={**os.environ, "BM_CHECKIN_TEST": "1"} if test else None).returncode == 0
    except (OSError, subprocess.TimeoutExpired):
        return False


ALERT_ERRORS_FILE = Path.home() / ".config" / "backupmanager" / "alert-errors.log"


def report_attachment(path: str) -> tuple[str, bytes] | None:
    """A skipped-files report to attach to an alert: (file name, its text, cut to ~7 MB) — only a plain file named like
    one, in a folder called "skipped" (or root's outbox): never any other file of yours, whatever a note says."""
    try:
        p = Path(path or "")
        if not path or p.is_symlink() or not p.is_file() or not re.fullmatch(r"[A-Za-z0-9_.@-]+--20\d\d-[0-9_-]+\.txt", p.name):
            return None
        if p.parent.name != "skipped" and not str(p.resolve()).startswith(str(OUTBOX_BASE) + "/"):
            return None
        with open(p, "rb") as fh:
            data = fh.read(7_000_001)
        if len(data) > 7_000_000:
            data = data[:7_000_000] + f"\n\n... cut here: too big for the alert. The whole list is in {p} on {socket.gethostname()}\n".encode()
        return p.name, data
    except OSError:
        return None


def _multipart(fields: dict, files: list) -> tuple[bytes, str]:
    """A multipart/form-data body (fields: name → text; files: (name, file name, bytes, type))."""
    import uuid
    b = "bm" + uuid.uuid4().hex
    out = b""
    for k, v in fields.items():
        out += (f'--{b}\r\nContent-Disposition: form-data; name="{k}"\r\nContent-Type: application/json\r\n\r\n'
                ).encode() + v.encode() + b"\r\n"
    for k, fn, data, ctype in files:
        out += (f'--{b}\r\nContent-Disposition: form-data; name="{k}"; filename="{fn}"\r\nContent-Type: {ctype}\r\n\r\n'
                ).encode() + data + b"\r\n"
    return out + f"--{b}--\r\n".encode(), f"multipart/form-data; boundary={b}"


def alert_unsent(errors: list, lasting: bool = False) -> set:
    """The services worth another try, from what went wrong. Not: a popup nobody was there to see (it'd pop up out of the
    blue later), and addresses the mail server refused for good while others took the mail — those got it again and again.
    lasting: leave out answers that won't change in two minutes too (a revoked token, a deleted address)."""
    return {e.split(":", 1)[0] for e in errors if not (lasting and re.search(r"HTTP (Error )?4(?!08|29)[0-9][0-9]", e))} \
        - {"desktop", EMAIL_REFUSED}


EMAIL_REFUSED = "email (some addresses)"


def _mail_refused(refused: dict) -> list[str]:
    """What to say of addresses the server refused: those it may take later (a 4xx answer) each on its own — tried again alone."""
    def code(v) -> int:
        return int(v[0]) if isinstance(v, (tuple, list)) and v and str(v[0]).isdecimal() else 0
    late = [a for a, v in refused.items() if 400 <= code(v) < 500]
    gone = [a for a in refused if a not in late]
    return [f"email to {a}: refused for now ({code(refused[a])})" for a in late] + \
        ([f"{EMAIL_REFUSED}: refused for " + ", ".join(gone)] if gone else [])


def send_notifications(*a, **k) -> list[str]:
    """Send to every configured channel (see _send_notifications) — and what couldn't be sent is written down: a
    wrong mail password or a revoked token used to lose every alert without a trace. 🩺 Setup Doctor shows it."""
    errors = _send_notifications(*a, **k)
    bad = [e for e in errors if not e.startswith("desktop:")]   # (no desktop session for a timer: not a problem)
    if bad:
        with contextlib.suppress(Exception):
            ALERT_ERRORS_FILE.parent.mkdir(parents=True, exist_ok=True)
            old = ALERT_ERRORS_FILE.read_text(errors="replace").splitlines()[-49:] if ALERT_ERRORS_FILE.exists() else []
            # (no address, login or quoted part kept: a URL with a password in it ends up in an error's text —
            # "nonnumeric port: 'PASSWORD@host'")
            def _clean(e: str) -> str:
                e = re.sub(r"\w+://\S+", "<address>", e)
                e = re.sub(r"'[^']*'|\"[^\"]*\"", "<…>", e)
                return re.sub(r"\S*@\S+", "<…>", e)
            new = [f"{int(time.time())}\t" + _clean(e)[:300].replace("\n", " ") for e in bad]
            ALERT_ERRORS_FILE.write_text("\n".join((old + new)[-50:]) + "\n")
            os.chmod(ALERT_ERRORS_FILE, 0o600)
    return errors


def _send_notifications(state: dict, title: str, text: str, ok: bool = False, discord: bool = True,
                       is_success_event: bool = False, source: str = "", detail: str = "",
                       report: dict | None = None, webhook: str | None = None, color: int | None = None,
                       extras: bool = True, only: set | None = None, attach: str = "") -> list[str]:
    """Send to every configured channel. Returns what went wrong (empty = all fine). 'source' names the part of
    backupmanager that's reporting (shown as the sender / subject prefix). report["sent"] = how many arrived.
    webhook: the Discord channel to use (None = the default one); color: the Discord colour (else red / green);
    extras=False: Discord only (a job set to send there only). A success goes to the other services only when
    'on success' is set there — to Discord it goes, as the scripts' own messages always did."""
    report = report if report is not None else {}
    report["sent"] = 0
    source = source or "backupmanager"
    detail = detail or socket.gethostname()
    tagged = f"[{source}] {title}" if source != "backupmanager" else title
    import urllib.request
    cfg, sec = notify_cfg(state), notify_secrets()
    if is_success_event and not cfg.get("on_success"):
        if webhook is None:
            return []
        extras = False   # (a job's own success message: Discord only, like its script would have sent it)
    errors = []
    hook = default_webhook(state) if webhook is None else webhook
    att = report_attachment(attach) if attach else None   # (📄 what a run didn't back up: Discord, ntfy, email, Apprise)

    class _NoRedirect(urllib.request.HTTPRedirectHandler):
        # (a redirect is an error, never followed: urllib copies every header — ntfy's and Gotify's tokens too — to
        # wherever it points, another server or plain http; and the alert itself was lost while counted as sent)
        def redirect_request(self, *a, **k):
            return None
    opener = urllib.request.build_opener(_NoRedirect)

    def fetch(req) -> None:
        # (one total time limit per service: a server that trickles a byte every few seconds never ends a read, so
        # the per-read timeout alone let it hold up every service after it — and the backup run sending it)
        import threading
        box: dict = {}

        def go():
            try:
                opener.open(req, timeout=20).read(65536)
            except BaseException as e:  # noqa: BLE001
                box["e"] = e
        t = threading.Thread(target=go, daemon=True)
        t.start()
        t.join(45)
        if t.is_alive():
            raise TimeoutError("no answer within 45 s")
        if "e" in box:
            raise box["e"]

    def post(url: str, data: bytes, headers: dict) -> None:
        req = urllib.request.Request(url, data=data, headers={"User-Agent": "backupmanager", **headers})
        try:
            fetch(req)
        except urllib.error.HTTPError as e:
            if 300 <= e.code < 400:      # (a redirect: never followed — say where to, so it can be put right)
                raise RuntimeError(f"the server sends it on to {e.headers.get('Location') or 'another address'} - "
                                   "put that address in Notifications instead (often the https:// one)") from None
            if e.code != 429:      # ("too many at once" — several jobs failing together: once more, after the wait)
                raise
            import time
            try:
                wait = float(e.headers.get("Retry-After") or 2)
            except ValueError:
                wait = 2
            time.sleep(min(max(wait, 0.5), 10))
            fetch(req)
        report["sent"] += 1

    def without_report(e: Exception) -> bool:
        """Is the text worth sending alone? Yes when the server refused the report, hung up in the middle of it (too big: that came
        back as a broken pipe, not as its answer), or it took longer than the time limit (several MB over a slow line: no try ever
        got through, and a warning that came twice is better than none). Anything else isn't tried twice."""
        import ssl
        if isinstance(e, urllib.error.HTTPError):
            return 400 <= e.code < 500
        why = getattr(e, "reason", None) if isinstance(e, urllib.error.URLError) else e
        return isinstance(why, (BrokenPipeError, ConnectionResetError, ssl.SSLEOFError, TimeoutError))

    def want(ch: str) -> bool:   # (only: a note tried again — just the services it didn't reach before)
        return only is None or ch in only

    if want("Discord") and discord and hook and hook.startswith("https://"):
        try:
            pl = json.dumps(tag_payload(
                {"embeds": [{"title": title, "description": text[:3800],
                             "color": color if color is not None else (COLOR_OK if ok else 15158332)}]},
                source, detail))
            if att:
                body, ctype = _multipart({"payload_json": pl}, [("files[0]", att[0], att[1], "text/plain")])
                try:
                    post(hook, body, {"Content-Type": ctype})
                except Exception as e:
                    if not without_report(e):
                        raise
                    post(hook, pl.encode(), {"Content-Type": "application/json"})
            else:
                post(hook, pl.encode(), {"Content-Type": "application/json"})
        except Exception as e:
            errors.append(f"Discord: {e}")
    if not extras:
        return errors
    if want("ntfy") and cfg.get("ntfy_url"):
        try:
            import base64     # (a title with emoji / accents: encoded, not stripped — RFC 2047, which ntfy reads)
            h = {"Title": "=?UTF-8?B?" + base64.b64encode(tagged.encode()).decode() + "?=",
                 "Priority": "default" if ok else "high", "Tags": "white_check_mark" if ok else "warning"}
            if sec.get("ntfy_token"):
                h["Authorization"] = f"Bearer {sec['ntfy_token']}"
            body = text.encode()[:3900].decode("utf-8", "ignore").encode()
            if att:   # (the report as the attachment, the text as the message — a server that refuses attachments:
                try:  # the text alone; any other failure isn't tried twice, so it never arrives two times)
                    post(cfg["ntfy_url"], att[1], {**h, "Filename": att[0], "Message": "=?UTF-8?B?" + base64.b64encode(
                        body[:2000].decode("utf-8", "ignore").encode()).decode() + "?="})
                except Exception as e:
                    if not without_report(e):
                        raise
                    post(cfg["ntfy_url"], body, h)
            else:
                post(cfg["ntfy_url"], body, h)   # (longer: an attachment)
        except Exception as e:
            errors.append(f"ntfy: {e}")
    if want("Gotify") and cfg.get("gotify_url") and sec.get("gotify_token"):
        try:
            # (the token in a header, not the address: addresses end up in web servers' access logs)
            post(cfg["gotify_url"].rstrip("/") + "/message",
                 json.dumps({"title": tagged, "message": f"{source} · {detail}\n\n{text}",
                             "priority": 4 if ok else 8}).encode(),
                 {"Content-Type": "application/json", "X-Gotify-Key": sec["gotify_token"]})
        except Exception as e:
            errors.append(f"Gotify: {e}")
    mail_to = [] if only is None else [c[9:] for c in sorted(only) if c.startswith("email to ")]   # (those addresses alone)
    if (want("email") or mail_to) and cfg.get("email_to") and cfg.get("smtp_host"):
        try:
            import smtplib
            mail_to = [] if want("email") else mail_to
            from email.message import EmailMessage
            m = EmailMessage()
            from email.utils import formatdate, make_msgid
            m["Subject"], m["To"] = tagged, cfg["email_to"]
            m["Date"], m["Message-ID"] = formatdate(localtime=True), make_msgid(domain="backupmanager.invalid")   # (without: spam)
            m["From"] = cfg.get("email_from") or cfg.get("smtp_user") or f"backupmanager@{socket.gethostname()}"
            m.set_content(f"From: {source} · {detail}\n\n{text}")
            if att:
                m.add_attachment(att[1], maintype="text", subtype="plain", filename=att[0])
            port = int(cfg.get("smtp_port") or 587)
            import ssl
            tls = ssl.create_default_context()   # the server's certificate is checked (else anyone in between
            if cfg.get("smtp_verify") is False:   # (your choice, for a self-signed one: Notifications › email)
                tls.check_hostname, tls.verify_mode = False, ssl.CERT_NONE
            if cfg.get("smtp_security") == "ssl":   # could read the login)
                srv = smtplib.SMTP_SSL(cfg["smtp_host"], port, timeout=30, context=tls)
            else:
                srv = smtplib.SMTP(cfg["smtp_host"], port, timeout=30)
            try:   # (closed whatever happens: a refused login doesn't leave the connection open)
                if cfg.get("smtp_security") == "starttls":
                    srv.starttls(context=tls)
                if cfg.get("smtp_user"):
                    # (no encryption: the login would cross the network readable by anyone on the way — only to a
                    # mail relay on this computer)
                    if cfg.get("smtp_security") not in ("ssl", "starttls") and \
                            not smtp_host_is_local(cfg.get("smtp_host", "")):
                        raise RuntimeError("not sent: with Security 'None' your mail login would go unencrypted — "
                                           "choose STARTTLS or SSL (Notifications › Email)")
                    srv.login(cfg["smtp_user"], sec.get("smtp_pass", ""))
                try:
                    refused = srv.send_message(m, to_addrs=mail_to or None)
                    report["sent"] += 1
                except smtplib.SMTPRecipientsRefused as e:
                    if not mail_to:       # (nobody has it: all of it is tried again)
                        raise
                    refused = e.recipients
                errors.extend(_mail_refused(refused))
                with contextlib.suppress(Exception):      # (it has the mail: a server that just hangs up is no failure — it was sent 4 times)
                    srv.quit()
            finally:
                srv.close()
        except Exception as e:
            errors.extend([f"email to {a}: {e}" for a in mail_to] or [f"email: {e}"])
    if want("Webhook") and sec.get("webhook_url"):      # n8n, Home Assistant, Node-RED, Zapier, Make…: plain JSON
        try:
            post(sec["webhook_url"], json.dumps({
                "title": title, "text": text, "ok": ok, "status": "ok" if ok else "problem", "source": source,
                "detail": detail, "host": socket.gethostname(), "time": time.strftime("%Y-%m-%dT%H:%M:%S%z"),
                "app": "backupmanager", "version": APP_VERSION}).encode(), {"Content-Type": "application/json"})
        except Exception as e:
            errors.append(f"Webhook: {e}")
    if want("Apprise") and sec.get("apprise_urls"):
        if not shutil.which("apprise"):
            errors.append("Apprise: not installed (pip install apprise, or your package manager)")
        else:
            cf = ""
            try:
                fd, cf = tempfile.mkstemp(prefix="bm-apprise-", suffix=".txt")   # the URLs hold tokens: not on argv
                with os.fdopen(fd, "w") as fh:
                    fh.write("\n".join(u.strip() for u in sec["apprise_urls"].split() if u.strip()) + "\n")
                r = subprocess.run(["apprise", "-t", tagged, "-b", f"{source} · {detail}\n\n{text}"[:3800],
                                    "-n", "success" if ok else "failure", "--config", cf] +
                                   (["--attach", str(attach)] if att else []),
                                   capture_output=True, text=True, timeout=60)
                if r.returncode != 0:
                    errors.append(f"Apprise: {(r.stderr or r.stdout).strip()[-200:]}")
                else:
                    report["sent"] += 1
            except (OSError, subprocess.TimeoutExpired) as e:
                errors.append(f"Apprise: {e}")
            finally:
                if cf:
                    with contextlib.suppress(OSError):
                        os.unlink(cf)
    if want("desktop") and cfg.get("desktop") and shutil.which("notify-send"):
        # a desktop notification — nothing to set up. Sent from a timer or root's outbox (no desktop session of its
        # own): through your session's message bus, if you're logged in (if not, the other services still get it)
        env = dict(os.environ)
        bus = f"/run/user/{os.getuid()}/bus"
        if not env.get("DBUS_SESSION_BUS_ADDRESS") and os.path.exists(bus):
            env["DBUS_SESSION_BUS_ADDRESS"] = f"unix:path={bus}"
        elif not env.get("DBUS_SESSION_BUS_ADDRESS"):
            # (a system without systemd's per-user bus — the session started its own: read from one of your
            # desktop's programs)
            found = _session_bus_from_procs()
            if found:
                env["DBUS_SESSION_BUS_ADDRESS"] = found
        try:
            r = subprocess.run(["notify-send", "-a", "backupmanager", "-u", "normal" if ok else "critical",
                                "-i", "dialog-information" if ok else "dialog-warning", "--", tagged[:200], text[:600]],
                               env=env, capture_output=True, text=True, timeout=15)
            if r.returncode == 0:
                report["sent"] += 1
            else:
                errors.append(f"desktop: {(r.stderr or '').strip()[-150:] or 'no desktop session'}")
        except (OSError, subprocess.TimeoutExpired) as e:
            errors.append(f"desktop: {e}")
    return errors


def _session_bus_from_procs() -> str:
    """Your desktop session's message bus address, read from one of your own running programs (only yours are
    readable)."""
    uid = os.getuid()
    try:
        pids = [p for p in os.listdir("/proc") if p.isdecimal()]
    except OSError:
        return ""
    for pid in sorted(pids, key=int, reverse=True):   # (the newest first: an old tmux / ssh may hold a dead one)
        try:
            if os.stat(f"/proc/{pid}").st_uid != uid:
                continue
            with open(f"/proc/{pid}/environ", "rb") as fh:
                for kv in fh.read().split(b"\0"):
                    if kv.startswith(b"DBUS_SESSION_BUS_ADDRESS="):
                        addr = kv.split(b"=", 1)[1].decode("utf-8", "replace")
                        path = addr.split("unix:path=", 1)[1].split(",", 1)[0] if "unix:path=" in addr else ""
                        if not path or os.path.exists(path):
                            return addr
        except OSError:
            continue
    return ""


def outbox_dir() -> Path:
    return OUTBOX_BASE / str(os.getuid())


def _outbox_job(state: dict, kind: str, name: str) -> dict | None:
    if kind == "sync":
        return next((j for j in state.get("syncs", []) if j.get("id") == name), None)
    if kind == "replication":
        return next((j for j in state.get("replications", []) if j.get("name") == name), None)
    if kind in ("backrest", "check", "drill"):
        for plan in state.get("backrest_jobs", []):
            if plan.get("name") == name or any(d.get("name") == name for d in plan.get("merged_plans") or []):
                return plan
    return None


def _color_level(color: int) -> str:
    return "success" if color == COLOR_OK else ("warning" if color in (15105570, 16753920, 16776960) else "error")


def _alert_gate(key: str, policy: str, ok: bool, commit: bool = True) -> str | None:
    """The repeat rule for one alert: None = not this time; else the title to send ("@@T@@" = the note's own).
    commit=False: only decide (the state is saved by a second call once it was really sent — a note that couldn't be
    delivered is tried again later as the same alert, not counted as a repeat)."""
    d = Path(os.environ.get("XDG_CACHE_HOME") or Path.home() / ".cache") / "backupmanager" / "alert-gate"
    f = d / re.sub(r"[^A-Za-z0-9_.-]", "_", "root-" + key)
    try:
        s, last, n = (f.read_text().split() + ["ok", "0", "0"])[:3]
        last, n = int(last), int(n)
    except (OSError, ValueError):
        s, last, n = "ok", 0, 0
    now = int(time.time())
    if last > now:      # (the clock was ahead when it was written — a dual-boot PC, a bad clock: never "too soon")
        last = 0

    def put(*v) -> None:
        if not commit:
            return
        with contextlib.suppress(OSError):
            d.mkdir(parents=True, exist_ok=True)
            f.write_text(" ".join(map(str, v)))
    if ok:
        put("ok", now, 0)
        return "✅ Recovered: @@T@@" if s == "fail" else "@@T@@"
    if s == "fail":
        n += 1
        if policy == "once" or (policy != "always" and now - last < 3600):
            put("fail", last, n)
            return None
        put("fail", now, n)
        return f"@@T@@ (still failing: {n} times since the first alert)"
    put("fail", now, 1)
    return "@@T@@"


WARN_KINDS = ("empty|hold no files|be read|read error|retention|not thinned|thinned|clock|later than now|skipped|switched off|prune|"
              "pre-backup|snapshot|marker|copy|locked|space|full")     # (the scripts' rule and the outbox's: one list)


WARN_PLACES = "skipped|marker|missing drive|not there"      # (these are about a place: another drive that's away is other news)


def _warn_gate(key: str, title: str, how: str, commit: bool = True, detail: str = "") -> bool:
    """A root job's warning that keeps coming back (the scripts' own rule: alert_gate_bash): may it go out now?"""
    d = Path(os.environ.get("XDG_CACHE_HOME") or Path.home() / ".cache") / "backupmanager" / "alert-gate"
    import hashlib
    if "gone" in title or "EMPTY" in title:
        return True
    kinds = " ".join(sorted({x.lower() for x in re.findall(WARN_KINDS, detail, re.I)}))
    # (only from the lines that are about a place — never the report's own path, ".../skipped/...", or an unreadable file named beside it)
    about = "\n".join(ln for ln in detail.split("\n") if "📄" not in ln and (re.search(WARN_PLACES, title, re.I) or
                                                                             re.search(WARN_PLACES, ln, re.I)))
    kinds += " " + " ".join(sorted({re.sub(r"[:.]*$", "", re.sub(r"[0-9]+", "N", x)) for x in
                                    re.findall(r"(?:/|[A-Za-z0-9_.-]+:)[^ ,;)\n]+", about)}))
    f = d / (re.sub(r"[^A-Za-z0-9_.-]", "_", "root-warn-" + key) + "-" +
             hashlib.md5((re.sub(r"[0-9]+", "N", title) + " " + kinds).encode("utf-8", "replace")).hexdigest()[:12])
    try:
        last = int(f.read_text())
    except (OSError, ValueError):
        last = 0
    now = int(time.time())
    if 0 < last <= now and how != "always" and (how == "once" or now - last < 82800):
        return False
    if commit:
        with contextlib.suppress(OSError):
            d.mkdir(parents=True, exist_ok=True)
            f.write_text(str(now))
    return True


def _warn_over(key: str) -> None:
    d = Path(os.environ.get("XDG_CACHE_HOME") or Path.home() / ".cache") / "backupmanager" / "alert-gate"
    for f in d.glob(re.sub(r"[^A-Za-z0-9_.-]", "_", "root-warn-" + key) + "-*") if d.is_dir() else []:
        with contextlib.suppress(OSError):
            f.unlink()


def root_ok_file(kind: str, name: str) -> Path:
    base = Path(os.environ.get("XDG_CACHE_HOME") or Path.home() / ".cache") / "backupmanager" / "root-ok"
    return base / re.sub(r"[^A-Za-z0-9_.-]", "_", f"{kind}-{name}")


def deliver_outbox_note(state: dict, note: dict, checkin: bool = True, only: set | None = None,
                        left: list | None = None, retry: dict | None = None) -> bool:
    """Send one note on. True = done with it (sent, or nothing to send to). checkin=False: its check-in was done on
    an earlier try (a ping sent again a minute later could undo a newer one). left: filled with the services it
    didn't reach while others got it (tried again later, those only); only: send to just those (a retry).
    retry: in — the title and kind the first try sent (a "✅ Recovered" stays one); out — filled for the next try."""
    job = _outbox_job(state, str(note.get("kind", "")), str(note.get("job", "")))
    host = socket.gethostname()
    if note.get("checkin") == "ok" and note.get("kind") in ("replication", "snapshot"):
        with contextlib.suppress(OSError, TypeError, ValueError):    # (when it last worked: the daily check reads it)
            f = root_ok_file(str(note["kind"]), str(note.get("job") or ""))
            f.parent.mkdir(parents=True, exist_ok=True)
            f.write_text(str(int(note.get("time") or time.time())))
    # ("fine": a check or a drill that passed — the repeat rule starts over, but it's no backup to check in for)
    if checkin and note.get("checkin") in ("ok", "fail"):
        checkin_send(note["checkin"], str(note.get("source") or "job"), str(note.get("name") or note.get("job") or ""))
    def _mend(s) -> str:   # (a note's text cut in the middle of a character)
        return str(s or "").encode("utf-8", "surrogatepass").decode("utf-8", "replace")
    title = _mend(note.get("title"))
    gkey = f"{note.get('kind') or note.get('source')}-{note.get('job') or ''}"
    policy = (job or {}).get("alert_repeat", "hourly")
    if not title and note.get("checkin") in ("ok", "fine"):
        # (a success that only checks in: the repeat rule starts over — and after a failure, it's said once:
        # "✅ Recovered", as your own jobs say it; a root job used to go quiet, so you never learnt it was fixed)
        # (decided only: the rule below records it once it really went out — a send that failed is tried again
        # as "Recovered", not dropped)
        g = _alert_gate(gkey, policy, True, commit=False)
        if (g or "").startswith("✅ Recovered") and (job or {}).get("alert") != "off":
            what = f"{note.get('source') or note.get('kind') or 'job'} {note.get('job') or ''}".strip()
            title = f"{what} on {host}"       # (the rule below puts "✅ Recovered: " in front)
            note = {**note, "title": title, "color": COLOR_OK, "detail": "It ran fine again after failing."}
        else:
            _alert_gate(gkey, policy, True)
    if note.get("checkin") in ("ok", "fine") and not re.search(r"warning|⚠", title):
        _warn_over(gkey)
    if title and re.search(r"(finished|completed) with warnings", title, re.I):
        _alert_gate(gkey, policy, True)   # (it worked: the failure before it is over — the next one alerts again)
    if not title or (job or {}).get("alert") == "off":
        return True
    try:
        color = int(note.get("color") or 15158332)
    except (TypeError, ValueError):
        color = 15158332
    ok = color == COLOR_OK
    # repeats (the same rule as your own jobs' scripts): a failure alerts once, then hourly "still failing" (or not
    # again, or every time — the job's setting); when it works again, one "✅ Recovered"
    # (a sync's script applied the rule already; a warning goes as it is)
    # (disk health remembers by itself what it said: a new problem within the hour of another message was dropped for good)
    ruled = str(note.get("kind")) not in ("sync", "disk-health") and color in (COLOR_OK, 15158332) and only is None
    gate = _alert_gate(gkey, policy, ok, commit=False) if ruled else "@@T@@"
    # (root's syncs too: their script leaves the "once a day" to this side)
    warns = str(note.get("kind")) not in ("disk-health", "firewall") and color not in (COLOR_OK, 15158332) and only is None \
        and not str(title).startswith("✅")
    said = str(title)
    how = str(notify_cfg(state).get("warn_repeat") or "daily")
    if warns and not _warn_gate(gkey, said, how, commit=False, detail=str(note.get("detail") or "")):
        return True
    if gate is None:
        _alert_gate(gkey, policy, ok)        # (counted as a repeat that wasn't sent)
        return True
    force = gate.startswith("✅ Recovered") or title.startswith("✅ Recovered")
    title = gate.replace("@@T@@", title)
    if only is not None and retry and retry.get("title"):
        title, force = str(retry["title"]), bool(retry.get("force"))
    if retry is not None:
        retry.update(title=title, force=force)
    hook = job_webhook(state, job) if job is not None else default_webhook(state)
    levels = notify_cfg(state).get("discord_levels")   # (an empty list: every kind switched off — none sent)
    if _color_level(color) not in (["error", "warning", "success"] if levels is None else levels) and not force:
        hook = ""          # ("Recovered" goes even where success messages are off)
    rep: dict = {}
    errors = send_notifications(state, title, _mend(note.get("detail")), ok=ok, is_success_event=ok and not force,
                                source=str(note.get("source") or "backupmanager"),
                                detail=f"{note.get('job') or host} on {host}", report=rep, webhook=hook or "",
                                color=color, extras=job_extras(state, job) if job is not None else True, only=only,
                                attach=str(outbox_dir() / os.path.basename(str(note["attach"]))) if note.get("attach") else "")
    if left is not None and rep.get("sent") and errors:
        left.extend(sorted(alert_unsent(errors)))
    if ruled and (rep.get("sent") or not errors):
        _alert_gate(gkey, policy, ok)        # (it went out: now it counts)
    if warns and (rep.get("sent") or not errors):
        _warn_gate(gkey, said, how, detail=str(note.get("detail") or ""))
    # (tried again, and all that's left will never take it: done)
    return bool(rep.get("sent")) or not errors or (only is not None and not alert_unsent(errors))


def deliver_outbox(state: dict, budget: float | None = None) -> int:
    """Send on every note not sent yet (--deliver-outbox: the service that runs as you; also every --watch run).
    Returns how many were sent. One delivery at a time (a lock: two at once would send a note twice); notes that
    arrive while it runs are picked up before it ends. Notes stay in root's folder (you can't remove them): what's
    been sent — and whose check-in was done — is remembered here."""
    import fcntl
    try:
        CONFIG_DIR.mkdir(parents=True, exist_ok=True)
        lock = open(CONFIG_DIR / "outbox.lock", "a")
    except OSError:
        return 0
    try:
        try:
            fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except OSError:
            return 0   # another delivery is running: it picks these up too
        raw = {}
        spare = Path(os.environ.get("XDG_RUNTIME_DIR") or f"/run/user/{os.getuid()}") / "backupmanager-outbox-seen.json"
        for f in sorted((OUTBOX_SEEN, spare), key=lambda p: p.stat().st_mtime if p.exists() else 0, reverse=True):
            with contextlib.suppress(OSError, ValueError):      # (the newest one that can be read)
                raw = json.loads(f.read_text())
                break
        raw = raw if isinstance(raw, dict) else {}
        if raw and "done" not in raw:   # (the older format: name → time, all of them sent)
            raw = {"done": raw, "ck": dict(raw)}
        done, ck = dict(raw.get("done") or {}), dict(raw.get("ck") or {})
        first = dict(raw.get("first") or {})   # note → when it was first tried (two days count from there: one waiting
        # while this computer was off, or nobody logged in, was dropped after a single try)
        part = dict(raw.get("part") or {})   # note → the services it hasn't reached yet (others got it)
        started = time.monotonic()

        def save() -> bool:   # after every note: a delivery stopped half-way never sends what it already sent
            for where in (OUTBOX_SEEN, spare):      # (your disk is full: in memory, till you log out — every alert was sent again
                tmp = ""                            # every 15 minutes)
                try:
                    fd, tmp = tempfile.mkstemp(dir=str(where.parent), prefix=".outbox-seen-")
                    with os.fdopen(fd, "w") as fh:
                        json.dump({"done": done, "ck": ck, "part": part, "first": first}, fh)
                    os.replace(tmp, where)
                    if where == OUTBOX_SEEN:
                        # (only tidying: the list IS saved. A runtime folder that can't be written made this fail, and
                        # delivery stopped after each note as if nothing could be remembered)
                        with contextlib.suppress(OSError):
                            spare.unlink(missing_ok=True)
                    return True
                except OSError:
                    if tmp:
                        with contextlib.suppress(OSError):
                            os.unlink(tmp)
            return False
        n = 0
        tried: set[str] = set()
        for _round in range(5):   # (notes that arrive meanwhile are picked up; each one is tried once a run)
            try:
                files = sorted(p for p in outbox_dir().glob("*.json") if p.is_file())
            except OSError:
                files = []
            todo = [f for f in files if f.name not in done and f.name not in tried]
            if not todo:
                break
            now = time.time()
            for f in todo:
                if budget is not None and time.monotonic() - started > budget:
                    break   # (the uptime check's turn: the outbox service and its timer send the rest)
                tried.add(f.name)
                try:
                    note = json.loads(f.read_text(errors="replace")[:400000])
                except (OSError, ValueError):
                    done[f.name] = now   # unreadable or half-written by an older version: skipped
                    continue
                if not isinstance(note, dict):
                    done[f.name] = now
                    continue
                left: list = []
                pv = part.get(f.name)
                if isinstance(pv, list):          # (the first form of this: just the services)
                    pv = {"svc": pv}
                retry = dict(pv or {})
                try:
                    ok = deliver_outbox_note(state, note, checkin=f.name not in ck,
                                             only=set(pv["svc"]) if pv and pv.get("svc") else None, left=left,
                                             retry=retry)
                except Exception:  # noqa: BLE001
                    ok = False
                ck[f.name] = now
                if ok and left:      # (some services got it, some didn't: those are tried again, they alone —
                    # with the title it went out with: a "✅ Recovered" stays one)
                    part[f.name] = {"svc": left, "title": retry.get("title"), "force": retry.get("force")}
                    ok = False
                elif ok:
                    part.pop(f.name, None)
                if ok:
                    done[f.name] = now
                    n += 1
                    if not save():      # (what was sent can't be remembered anywhere: no more now, rather than each one again and again)
                        return n
                    continue
                old = now - float(first.setdefault(f.name, now)) > OUTBOX_GIVE_UP
                save()
                if old:
                    done[f.name] = now
                    log_activity("Alerts", "Couldn't send an alert for two days — dropped: "
                                 f"{str(note.get('title'))[:120]}")
            if budget is not None and time.monotonic() - started > budget:
                break
        names = {p.name for p in outbox_dir().glob("*.json")} if outbox_dir().is_dir() else set()
        for k in [k for k in done if k not in names]:   # root removed the old notes: forget them too
            done.pop(k)
        for k in [k for k in ck if k not in names]:
            ck.pop(k)
        for k in [k for k in part if k not in names or k in done]:
            part.pop(k)
        for k in [k for k in first if k not in names or k in done]:
            first.pop(k)
        save()
        return n
    finally:
        lock.close()
# <<< alert core


# --- bm-alert.py: the lines above, as a plain helper of their own (no backupmanager needed) ---
ALERT_BIN = CONFIG_DIR / "bin" / "bm-alert.py"
ALERT_HEADER = '''#!/usr/bin/env python3
# bm-alert.py — backupmanager's alert helper. Written by backupmanager (changes are overwritten); standard Python
# only, so your jobs' alerts, check-ins and root jobs' outbox notes keep arriving even without backupmanager.
#   bm-alert.py send TITLE COLOR DETAIL [SOURCE] [WHERE]   one alert to every service you set up
#   bm-alert.py deliver-outbox                             send on what root's jobs left in the 📮 outbox
# Settings: @@CONFIG@@ (state.json, notify-secrets.json, discord-channels/) — read when it runs.
from __future__ import annotations   # (also runs on an older python3, e.g. 3.9 on RHEL 9)
import contextlib, json, os, re, shutil, socket, subprocess, sys, tempfile, time
from pathlib import Path

APP_VERSION = "@@VERSION@@"
CONFIG_DIR = Path(@@CONFIG@@)
STATE_FILE = CONFIG_DIR / "state.json"
NOTIFY_SECRETS = CONFIG_DIR / "notify-secrets.json"
DISCORD_CHANNELS_DIR = CONFIG_DIR / "discord-channels"
DEFAULT_CHANNEL_FILE = DISCORD_CHANNELS_DIR / "_default.url"
CHECKIN_BIN = CONFIG_DIR / "bin" / "bm-checkin.sh"
OUTBOX_BASE = Path(@@OUTBOX@@)
OUTBOX_SEEN = CONFIG_DIR / "outbox-seen.json"
OUTBOX_GIVE_UP = @@GIVEUP@@
COLOR_OK = @@COLOROK@@
NOTIFY_DEFAULTS = @@DEFAULTS@@
_NOTIFY_STATE: dict = {}


def log_activity(*_a, **_k) -> None:   # (backupmanager's activity log: not kept by the helper)
    pass

'''
ALERT_MAIN = '''

def _alert_state() -> dict:
    try:
        st = json.loads(STATE_FILE.read_text())
    except (OSError, ValueError):
        st = {}
    _NOTIFY_STATE.update({"notify": st.get("notify") or {}})
    return st


def alert_main(argv: list) -> int:
    """send: like backupmanager's --notify (BM_DISCORD=1 sends to Discord here too; BM_EXTRAS=0 Discord only;
    BM_CHECKIN=0 no check-in; BM_NOTIFY_STRICT=1 exit 3 when nothing arrived). deliver-outbox: root's notes."""
    argv = [x.encode("utf-8", "surrogateescape").decode("utf-8", "replace") for x in argv]   # (cut text: mended)
    if argv[:1] == ["send"]:
        title, color, text, source, where = (list(argv[1:]) + [""] * 5)[:5]
        st = _alert_state()
        ok = color == str(COLOR_OK)
        c = int(color) if color.isdecimal() else 15158332
        rep = {"sent": 0}
        if os.environ.get("BM_EXTRAS") != "0":
            hook = None
            if os.environ.get("BM_DISCORD") == "1":
                lv = notify_cfg(st).get("discord_levels")
                hook = default_webhook(st) if _color_level(c) in (
                    ["error", "warning", "success"] if lv is None else lv) else ""
            # (the network isn't back yet after a sleep, a server restarting: tried again for about two minutes —
            # only what it didn't reach)
            only, got, left = None, 0, set()
            for wait in (15, 30, 60, None):
                errs = send_notifications(st, title, text, ok=ok, discord=os.environ.get("BM_DISCORD") == "1",
                                          is_success_event=ok and os.environ.get("BM_FORCE") != "1", source=source,
                                          detail=where, report=rep, webhook=hook, attach=os.environ.get("BM_ATTACH", ""),
                                          only=only)
                got += rep.get("sent") or 0      # (each try counts its own: one service that's broken for good hid that the
                # others had it all along — "once" was forgotten, and "Recovered" never said)
                # (an answer that won't change in two minutes — a revoked token, a deleted address — isn't tried again)
                only, left = alert_unsent(errs, lasting=True), alert_unsent(errs)
                if not only or wait is None:
                    break
                time.sleep(float(os.environ.get("BM_RETRY_WAIT") or wait))
            rep["sent"], rep["left"] = got, len(left)
        if os.environ.get("BM_NOTIFY_STRICT") == "2":
            rc = 0 if rep["sent"] else 4 if rep.get("left") else 5
        else:
            rc = 3 if os.environ.get("BM_NOTIFY_STRICT") == "1" and not rep["sent"] else 0
        if os.environ.get("BM_CHECKIN") != "0":
            with contextlib.suppress(Exception):
                # (a run that completed with warnings worked: without its check-in the outside monitor called it missing)
                checkin_send("ok" if ok or os.environ.get("BM_GATE_DONE") else "fail" if color == "15158332" else "", source,
                             re.sub(r" on \\S+$", "", where))
        return rc
    if argv[:1] == ["deliver-outbox"]:
        deliver_outbox(_alert_state())
        return 0
    print("usage: bm-alert.py send TITLE COLOR DETAIL [SOURCE] [WHERE]  |  bm-alert.py deliver-outbox")
    return 2


if __name__ == "__main__":
    sys.exit(alert_main(sys.argv[1:]))
'''


def alert_helper_text() -> str:
    """bm-alert.py: the header, the alert core exactly as this copy of backupmanager has it, and its commands.
    "" when the core can't be read from this file (it then isn't written)."""
    a, b = "# >>> alert core\n", "# <<< alert core\n"
    src = ""
    for f in (running_script_path(), Path(os.path.abspath(__file__))):   # (this file, however it was started)
        try:
            src = f.read_text(encoding="utf-8")
        except (OSError, UnicodeDecodeError):
            continue
        if a in src and b in src:
            break
    if a not in src or b not in src:
        return ""
    core = src[src.index(a) + len(a):src.index(b)]
    head = (ALERT_HEADER.replace("@@VERSION@@", APP_VERSION).replace("@@CONFIG@@", repr(str(CONFIG_DIR)))
            .replace("@@OUTBOX@@", repr(str(OUTBOX_BASE))).replace("@@GIVEUP@@", str(OUTBOX_GIVE_UP))
            .replace("@@COLOROK@@", str(COLOR_OK)).replace("@@DEFAULTS@@", repr(NOTIFY_DEFAULTS)))
    return head + core + ALERT_MAIN


def install_alert_helper() -> bool:
    """Write bm-alert.py when it's missing or this version's differs. Never raises; True = it's there."""
    text = alert_helper_text()
    if not text:
        return ALERT_BIN.exists()
    try:
        if ALERT_BIN.exists():
            have = ALERT_BIN.read_text(encoding="utf-8")
            if have == text:
                return True
            m = re.search(r'^APP_VERSION = "([0-9.]+)"', have, re.M)
            if m and version_tuple(m.group(1)) > version_tuple(APP_VERSION):
                return True   # (an older copy was opened: the newer helper stays)
        put_file(ALERT_BIN, text, 0o700, link=False)
        return True
    except OSError:
        return False


_SYS_PY: str | None = None


def system_python() -> str:
    """The computer's own Python for bm-alert.py (it needs nothing else — not backupmanager's private one), 3.7 or
    newer: openSUSE Leap 15's python3 is 3.6, where it can't even start — then a newer one installed beside it
    (python3.11 there), or the one running backupmanager."""
    global _SYS_PY
    if _SYS_PY:
        return _SYS_PY
    home = os.path.realpath(str(Path.home())) + os.sep
    for cand in ["python3"] + [f"python3.{m}" for m in range(15, 6, -1)]:
        p = next((d + "/" + cand for d in ("/usr/bin", "/usr/local/bin", "/bin") if os.access(d + "/" + cand, os.X_OK)),
                 None) or shutil.which(cand)
        if not p or os.path.realpath(p).startswith(home):   # (pyenv / conda: a home-folder program, not for root)
            continue
        rc, out = _run_quiet([p, "-c", "import sys; print(sys.version_info >= (3, 7))"], timeout=10)
        if rc == 0 and out.strip() == "True":
            _SYS_PY = p
            return p
    _SYS_PY = sys.executable
    return _SYS_PY


def alert_call_bash(args: str, env: str = "") -> str:
    """Bash (one command group): an alert with these (already quoted) arguments — TITLE COLOR DETAIL SOURCE WHERE —
    sent through bm-alert.py, then backupmanager's copy (if there) adds what only it does; a setup from before
    bm-alert.py: backupmanager's copy does it all, as it used to."""
    install_alert_helper()
    py = str(VENV_PYTHON) if VENV_PYTHON.exists() else system_python()
    a, b = shlex.quote(str(ALERT_BIN)), shlex.quote(str(CFGBAK_JOB_BIN))
    # (BM_AR: 0 someone got it · 4 set up, but nothing got through · 5 nothing set up besides Discord)
    return (f'{{ BM_AR=1; [ -f {a} ] && {{ {env}BM_NOTIFY_STRICT=2 {shlex.quote(system_python())} {a} send {args} >/dev/null 2>&1; BM_AR=$?; }}; '
            f'if [ "$BM_AR" = 0 ] || [ "$BM_AR" = 4 ] || [ "$BM_AR" = 5 ]; then '
            f'[ -f {b} ] && {env}BM_ALERTS_SENT=1 {shlex.quote(py)} {b} --notify {args} >/dev/null 2>&1; '
            f'elif [ -f {b} ]; then {env}{shlex.quote(py)} {b} --notify {args} >/dev/null 2>&1; fi; }}')


def alert_send_bash(env: str = "") -> str:
    """Bash: send "$TITLE" "$COLOR" "$DETAIL" (with BM_SOURCE / BM_DETAIL) — through bm-alert.py, then let
    backupmanager's copy (if it's there) add what only it does: metrics, the unusual-backup check.
    A setup from before bm-alert.py: backupmanager's copy does it all, as it used to.
    Sent in the FOREGROUND (each channel has its own time limit): a job run by a systemd timer is a oneshot unit, and
    systemd stops everything still running in it when the script ends — an alert sent in the background was cut off
    before it went out. 200>&-: the alert never holds the job's run lock (fd 200), so the next run isn't skipped."""
    # (the text capped: one huge log line made it "Argument list too long" — the alert lost on every channel)
    return ("{ DETAIL=$(printf '%s' \"${DETAIL:-}\" | tail -c 6000); " +
            alert_call_bash('"$TITLE" "$COLOR" "$DETAIL" "${BM_SOURCE:-}" "${BM_DETAIL:-}"', env) + "; } 200>&-")
