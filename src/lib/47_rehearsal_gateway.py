# --- 🔑 restore from scratch: a READ-ONLY gateway to your real repositories (your logins stay on this computer) ---
DR_VM_PORT = 8900      # in the VM: rest:http://127.0.0.1:8900+N/ (an ssh tunnel from this computer)


def dr_rclone_target(repo: str, env: dict) -> tuple[str | None, dict, str | None]:
    """A restic repository → (what `rclone serve restic` should serve, rclone's environment, or a REST URL).
    The cloud keys come from the job's own settings and only ever go to rclone on this computer."""
    e: dict[str, str] = {}
    if repo.startswith("rclone:"):
        return repo[7:], e, None
    if repo.startswith("/"):
        return repo, e, None
    if repo.startswith("rest:"):
        return None, e, repo[5:]
    if repo.startswith("sftp:"):
        m = re.match(r"^sftp://(?:([^@/]+)@)?([^:/]+)(?::(\d+))?/(.*)$", repo) or \
            re.match(r"^sftp:(?:([^@:]+)@)?([^:]+):()(.*)$", repo)
        if not m:
            return None, e, None
        user, host, port, path = m.groups()
        ssh = "ssh -o BatchMode=yes" + (f" -p {port}" if port else "") + f" {(user + '@') if user else ''}{host}"
        return f":sftp,ssh='{ssh}':{path}", e, None
    if repo.startswith("s3:"):
        rest = repo[3:]
        m = re.match(r"^(https?://[^/]+)/(.+)$", rest) or re.match(r"^([^/]+)/(.+)$", rest)
        if not m:
            return None, e, None
        ep, path = m.groups()
        if not ep.startswith("http"):
            ep = "https://" + ep
        e.update({"RCLONE_S3_ACCESS_KEY_ID": env.get("AWS_ACCESS_KEY_ID", ""),
                  "RCLONE_S3_SECRET_ACCESS_KEY": env.get("AWS_SECRET_ACCESS_KEY", "")})
        if env.get("AWS_DEFAULT_REGION"):
            e["RCLONE_S3_REGION"] = env["AWS_DEFAULT_REGION"]
        prov = "AWS" if "amazonaws.com" in ep else "Other"
        return f":s3,provider={prov},endpoint='{ep}':{path}", e, None
    if repo.startswith("b2:"):
        bucket, _x, path = repo[3:].partition(":")
        e.update({"RCLONE_B2_ACCOUNT": env.get("B2_ACCOUNT_ID", ""), "RCLONE_B2_KEY": env.get("B2_ACCOUNT_KEY", "")})
        return f":b2:{bucket}/{path.lstrip('/')}", e, None
    if repo.startswith("azure:"):
        cont, _x, path = repo[6:].partition(":")
        e.update({"RCLONE_AZUREBLOB_ACCOUNT": env.get("AZURE_ACCOUNT_NAME", ""),
                  "RCLONE_AZUREBLOB_KEY": env.get("AZURE_ACCOUNT_KEY", "")})
        return f":azureblob:{cont}/{path.lstrip('/')}", e, None
    if repo.startswith("gs:"):
        bucket, _x, path = repo[3:].partition(":")
        e.update({"RCLONE_GCS_SERVICE_ACCOUNT_FILE": env.get("GOOGLE_APPLICATION_CREDENTIALS", ""),
                  "RCLONE_GCS_PROJECT_NUMBER": env.get("GOOGLE_PROJECT_ID", "")})
        return f":gcs:{bucket}/{path.lstrip('/')}", e, None
    return None, e, None


def dr_readonly_proxy(listen_port: int, upstream: str, stats: dict, auth: str = ""):
    """An HTTP proxy that only lets reads through (GET / HEAD): anything that would add, change or delete is refused."""
    import http.client
    import urllib.parse
    from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
    u = urllib.parse.urlparse(upstream)
    base = u.path.rstrip("/")

    class H(BaseHTTPRequestHandler):
        protocol_version = "HTTP/1.1"

        def log_message(self, *_a) -> None:
            pass

        def _refuse(self) -> None:
            stats["refused"] = stats.get("refused", 0) + 1
            n = self.headers.get("Content-Length")
            if n and n.isdigit():
                self.rfile.read(min(int(n), 1 << 20))
            body = b"read-only gateway: changing the repository isn't allowed in a rehearsal\n"
            self.send_response(403)
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)

        do_POST = do_PUT = do_DELETE = do_PATCH = _refuse  # noqa: N815

        def _pass(self) -> None:
            conn = (http.client.HTTPSConnection if u.scheme == "https" else http.client.HTTPConnection)(
                u.hostname, u.port, timeout=600)
            hdr = {k: v for k, v in self.headers.items() if k.lower() in ("accept", "range", "if-none-match")}
            if auth:
                hdr["Authorization"] = auth
            try:
                conn.request(self.command, base + self.path, headers=hdr)
                r = conn.getresponse()
            except OSError as e:
                body = f"upstream: {e}\n".encode()
                self.send_response(502)
                self.send_header("Content-Length", str(len(body)))
                self.end_headers()
                self.wfile.write(body)
                return
            stats["requests"] = stats.get("requests", 0) + 1
            whole = None
            if r.getheader("Content-Length") is None and self.command == "GET":
                whole = r.read()          # e.g. a chunked listing: pass it on with its length
            self.send_response(r.status)
            for k, v in r.getheaders():
                if k.lower() in ("content-type", "content-length", "content-range", "accept-ranges", "etag"):
                    self.send_header(k, v)
            if whole is not None:
                self.send_header("Content-Length", str(len(whole)))
            self.end_headers()
            if self.command == "HEAD":
                r.read()
                return
            if whole is not None:
                self.wfile.write(whole)
                stats["bytes"] = stats.get("bytes", 0) + len(whole)
                return
            while True:
                chunk = r.read(1 << 16)
                if not chunk:
                    break
                self.wfile.write(chunk)
                stats["bytes"] = stats.get("bytes", 0) + len(chunk)

        do_GET = do_HEAD = _pass  # noqa: N815

    return ThreadingHTTPServer(("127.0.0.1", listen_port), H)


def dr_free_port(start: int, used: set) -> int:
    lp = listening_ports()
    p = start
    while p in lp or p in used:
        p += 1
    used.add(p)
    return p


def run_dr_gateway(folder: Path) -> int:
    """For the rehearsal's from-scratch sources: rclone serves each repository (append-only) on this computer's
    localhost, and a read-only proxy in front of it is what the VM reaches (through an ssh tunnel)."""
    plan = json.loads((folder / "plan.json").read_text())
    state = load_state()
    procs, servers, out, used = [], [], {}, set()
    stats: dict[str, dict] = {}
    for si, src in enumerate(plan["sources"]):
        if not any(it.get("src") == si and it["action"] == "scratch" for it in plan["items"]):
            continue
        ctx = dr_ctx(state, src)
        st = stats.setdefault(str(si), {"label": src["label"]})
        if not ctx or ctx["kind"] != "restic":
            st["error"] = "only restic repositories can be reached from the VM"
            continue
        target, renv, url = dr_rclone_target(ctx["repo"], {**os.environ, **(ctx.get("env") or {})})
        auth = ""
        if url:
            pu = __import__("urllib.parse").parse.urlparse(url)
            if pu.username:
                import base64
                auth = "Basic " + base64.b64encode(f"{pu.username}:{pu.password or ''}".encode()).decode()
                url = url.replace(f"{pu.username}:{pu.password}@" if pu.password else f"{pu.username}@", "", 1)
            upstream = url
        elif target:
            if not shutil.which("rclone"):
                st["error"] = "rclone isn't installed here (it serves the repository to the gateway)"
                continue
            rp = dr_free_port(19000 + si, used)
            env = {**os.environ, **(ctx.get("env") or {}), **renv}
            procs.append(subprocess.Popen(["rclone", "serve", "restic", target, "--addr", f"127.0.0.1:{rp}",
                                           "--append-only", "--log-level", "ERROR"], env=env,
                                          stdout=subprocess.DEVNULL, stderr=open(folder / f"gateway-rclone{si}.log", "w")))
            upstream = f"http://127.0.0.1:{rp}/"
        else:
            st["error"] = f"this kind of repository can't be served to the VM ({ctx['repo'].split(':')[0]}:)"
            continue
        gp = dr_free_port(18900 + si, used)
        srv = dr_readonly_proxy(gp, upstream, st, auth)
        threading.Thread(target=srv.serve_forever, daemon=True).start()
        servers.append(srv)
        out[str(si)] = {"host_port": gp, "vm_port": DR_VM_PORT + si}
        st["served"] = True
    (folder / "gateway.json").write_text(json.dumps(out))
    print(f"read-only gateway: {len(out)} repositor{'y' if len(out) == 1 else 'ies'}", flush=True)
    stop = threading.Event()
    signal.signal(signal.SIGTERM, lambda *_a: stop.set())
    signal.signal(signal.SIGINT, lambda *_a: stop.set())
    while not stop.wait(5):
        with contextlib.suppress(OSError):
            (folder / "gateway-stats.json").write_text(json.dumps(stats))
    with contextlib.suppress(OSError):
        (folder / "gateway-stats.json").write_text(json.dumps(stats))
    for srv in servers:
        srv.shutdown()
    for pr in procs:
        pr.terminate()
    return 0


def _dr_sudo() -> list[str]:
    return ["sudo", "-n"] if os.environ.get("BM_UNATTENDED") == "1" else ["sudo"]


def dr_stage(folder: Path) -> int:
    """On this computer: restore the chosen folders, open the big ones read-only, list what the VM shares."""
    plan = json.loads((folder / "plan.json").read_text())
    state = load_state()
    stage = Path(plan["stage"])
    full = plan.get("mode") == "full"
    work = stage / "full" if full else stage        # full: on the data disk rehearse.sh mounted there
    if full and not os.path.ismount(work):
        print(f"The data disk isn't mounted at {work}.")
        return 1
    restore, tree, mnt = work / "restore", work / "tree", stage / "mnt"
    stage.mkdir(parents=True, exist_ok=True)
    for d in (restore, tree, mnt):
        d.mkdir(parents=True, exist_ok=True)
    os.chmod(stage, 0o700)
    shares, notes, rc_all, tagn = [], [], 0, 0
    for si, src in enumerate(plan["sources"]):
        ctx = dr_ctx(state, src)
        if not ctx:
            notes.append(f"❌ {src['label']}: that job doesn't exist any more")
            rc_all = 1
            continue
        items = [it for it in plan["items"] if it.get("src") == si]
        rest = [it for it in items if it["action"] == "restore"]
        if plan.get("mode") == "scratch" and ctx["kind"] == "restic":
            hints = []
            for st in plan.get("stacks") or []:
                for f in (st["file"], st["dir"] + "/.env"):
                    sp = dr_unmap(f, ctx.get("maps") or [])
                    if any(it["action"] == "scratch" and (sp == it["path"] or sp.startswith(it["path"].rstrip("/") + "/"))
                           for it in items):
                        hints.append((sp, f))
            for sp, real in hints:
                txt = dr_read(ctx, {"id": src["snap_id"]}, sp)
                if txt is not None:
                    hp = stage / "hint" / real.lstrip("/")
                    hp.parent.mkdir(parents=True, exist_ok=True)
                    hp.write_text(txt)
        print(f"\n— {src['label']}: restoring {len(rest)} folder(s) from {src.get('time', '')[:16]}", flush=True)
        incl = []
        for it in rest:
            incl += it.get("files_only") or [it["path"]]
        if incl and ctx["kind"] == "restic":
            if ctx.get("sudo"):
                (stage / ".root").write_text("1")
            fd, lst = tempfile.mkstemp(prefix="bmdr-incl-")
            with os.fdopen(fd, "w") as fh:
                fh.write("\n".join(incl) + "\n")
            os.chmod(lst, 0o644)
            cmd = restic_ctx_cmd(ctx, "--no-lock", "restore", src["snap_id"], "--target", str(restore), "--include-file",
                                 lst) if restic_version() >= (0, 17, 0) else \
                restic_ctx_cmd(ctx, "--no-lock", "restore", src["snap_id"], "--target", str(restore),
                               *[a for p in incl for a in ("--include", p)])
            if ctx.get("sudo"):
                cmd = _dr_sudo() + cmd[2:]      # interactive: sudo may ask for your password
            r = subprocess.run(cmd)
            os.unlink(lst)
            if r.returncode:
                notes.append(f"⚠️ {src['label']}: restic restore ended with code {r.returncode}")
                rc_all = rc_all or (0 if r.returncode == 3 else 1)
        elif incl and ctx["kind"] == "borg":
            r = subprocess.run(["borg", "extract", "--bypass-lock", f"::{src['snap_id']}", *[p.lstrip("/") for p in incl]],
                               cwd=restore, env=_ctx_env(ctx))
            if r.returncode:
                notes.append(f"⚠️ {src['label']}: borg extract ended with code {r.returncode}")
                rc_all = 1
        elif incl:
            base = (src.get("paths") or ["/"])[0].rstrip("/")
            for p in incl:
                dst = restore / p.lstrip("/")
                dst.parent.mkdir(parents=True, exist_ok=True)
                r = subprocess.run(["kopia", "restore", src["snap_id"] + p[len(base):], str(dst)], env=_ctx_env(ctx))
                if r.returncode:
                    notes.append(f"⚠️ {src['label']}: kopia couldn't restore {p}")
        maps = ctx.get("maps") or []
        for it in rest:
            for p in it.get("files_only") or [it["path"]]:
                got = restore / p.lstrip("/")
                dest = tree / dr_target(p, maps).lstrip("/")
                if got.exists() or got.is_symlink():
                    dest.parent.mkdir(parents=True, exist_ok=True)
                    try:
                        os.replace(got, dest)
                    except OSError:
                        subprocess.run((["sudo", "-n"] if (stage / ".root").exists() else []) + ["mv", str(got), str(dest)])
        big = [it for it in items if it["action"] == "share"]
        if big:
            mp = mnt / f"src{si}"
            mp.mkdir(exist_ok=True)
            base = None
            if ctx["kind"] == "restic":
                cmd = restic_ctx_cmd(ctx, "--no-lock", "mount", "--allow-other", str(mp))
                if ctx.get("sudo"):
                    cmd = _dr_sudo() + cmd[2:]
                p = subprocess.Popen(cmd, stdout=subprocess.DEVNULL, stderr=open(stage / f"mount{si}.log", "w"),
                                     start_new_session=True)
                (stage / f"mount{si}.pid").write_text(str(p.pid))
                base = mp / "ids" / src["short_id"]
            elif ctx["kind"] == "borg":
                subprocess.run(["borg", "mount", "-o", "allow_other,ro", f"::{src['snap_id']}", str(mp)], env=_ctx_env(ctx))
                base = mp
            else:
                p = subprocess.Popen(["kopia", "mount", src["snap_id"], str(mp), "--fuse-allow-other"], env=_ctx_env(ctx),
                                     stdout=subprocess.DEVNULL, stderr=open(stage / f"mount{si}.log", "w"),
                                     start_new_session=True)
                (stage / f"mount{si}.pid").write_text(str(p.pid))
                base = mp
            for _ in range(60):
                if base.exists() if not ctx.get("sudo") else subprocess.run(["sudo", "-n", "test", "-d", str(base)]).returncode == 0:
                    break
                time.sleep(1)
            kbase = (src.get("paths") or ["/"])[0].rstrip("/") if ctx["kind"] == "kopia" else ""
            for it in big:
                d = str(base) + (it["path"][len(kbase):] if kbase else it["path"])
                shares.append({"tag": f"bmdr{tagn}", "dir": d, "target": dr_target(it["path"], maps),
                               "overlay": it.get("overlay", True), "kind": "backup", "label": src["label"]})
                tagn += 1
    for sy in plan.get("syncs") or []:
        if not sy.get("share"):
            continue
        mp = mnt / f"sync{tagn}"
        mp.mkdir(exist_ok=True)
        dest = sy["dest"]
        if dest.startswith("/") or dest.startswith("~"):
            dest = os.path.expanduser(dest)
            ok = subprocess.run(_dr_sudo() + ["mount", "--bind", dest, str(mp)]).returncode == 0 and \
                subprocess.run(_dr_sudo() + ["mount", "-o", "remount,bind,ro", str(mp)]).returncode == 0
        else:
            ok = subprocess.run(["rclone", "mount", dest, str(mp), "--read-only", "--allow-other", "--daemon",
                                 "--vfs-cache-mode", "off"]).returncode == 0
        if not ok:
            notes.append(f"⚠️ {sy['name']}: its copy ({sy['dest']}) couldn't be opened read-only")
            continue
        shares.append({"tag": f"bmdr{tagn}", "dir": str(mp), "target": sy["source"], "overlay": True, "kind": "sync",
                       "label": sy["name"]})
        tagn += 1
    for hf in plan.get("host_files") or []:
        for f in hf["files"]:
            if os.path.exists(f):
                dest = tree / f.lstrip("/")
                dest.parent.mkdir(parents=True, exist_ok=True)
                shutil.copy2(f, dest)
        notes.append(f"⚠️ {hf['name']}: its compose file isn't in your backups — taken from this computer for the "
                     "rehearsal (in a real disaster it would be gone)")
    if full:   # what goes into the VM before the data disk does: the compose files (to know the images)
        mins = []
        for st in plan.get("stacks") or []:
            for f in (st["file"], st["dir"] + "/.env"):
                if (tree / f.lstrip("/")).exists():
                    mins.append(f.lstrip("/"))
        (work / "min-files.txt").write_text("\n".join(mins) + "\n")
    (stage / "shares.json").write_text(json.dumps(shares, indent=1))
    (folder / "stage-notes.json").write_text(json.dumps(notes))
    for n in notes:
        print(n)
    print(f"\nRestored into {tree}; {len(shares)} folder(s) to share read-only.", flush=True)
    return rc_all


def dr_unstage(folder: Path) -> int:
    """Close the read-only views and delete the restored files."""
    try:
        plan = json.loads((folder / "plan.json").read_text())
    except (OSError, ValueError):
        return 1
    stage = Path(plan["stage"])
    if not str(stage).startswith(("/var/tmp/bmdr-", "/tmp/bmdr-")):
        print(f"Refusing to delete {stage} (not a rehearsal folder).")
        return 1
    mnt = stage / "mnt"
    if mnt.is_dir():
        for mp in sorted(mnt.iterdir()):
            for cmd in (["fusermount3", "-u", str(mp)], ["fusermount", "-u", str(mp)], _dr_sudo() + ["umount", "-l", str(mp)]):
                if shutil.which(cmd[0]) or cmd[0] == "sudo":
                    if subprocess.run(cmd, stderr=subprocess.DEVNULL).returncode == 0:
                        break
    for pidf in stage.glob("mount*.pid"):
        with contextlib.suppress(OSError, ValueError, ProcessLookupError):
            os.kill(int(pidf.read_text()), signal.SIGTERM)
    time.sleep(1)
    root = (stage / ".root").exists()
    if root:
        subprocess.run(_dr_sudo() + ["rm", "-rf", "--one-file-system", str(stage)])
    else:
        shutil.rmtree(stage, ignore_errors=True)
        if stage.exists():
            subprocess.run(_dr_sudo() + ["rm", "-rf", "--one-file-system", str(stage)])
    return 0


def dr_report_text(folder: Path) -> tuple[str, bool]:
    """report.json (from the VM) + timings + images + stage notes → the recovery report."""
    try:
        plan = json.loads((folder / "plan.json").read_text())
    except (OSError, ValueError):
        return "No rehearsal here.", False
    try:
        rep = json.loads((folder / "report.json").read_text())
    except (OSError, ValueError):
        rep = None
    try:
        notes = json.loads((folder / "stage-notes.json").read_text())
    except (OSError, ValueError):
        notes = []
    timings = []
    try:
        for line in (folder / "timings.txt").read_text().splitlines():
            s, _x, what = line.partition(" ")
            timings.append((int(s), what))
    except (OSError, ValueError):
        pass
    failed = next((w for _s, w in timings if w.startswith("FAILED")), "")
    L = [f"🚑 Recovery rehearsal “{plan['name']}” — {time.strftime('%Y-%m-%d %H:%M')}", ""]
    if rep is None:
        L.append("❌ It didn't get to the end" + (f": {failed[8:]}" if failed else " (no report from the VM)."))
        L += [""] + notes
        return "\n".join(L), False
    stacks = rep.get("stacks") or []
    iso = rep.get("isolation") or {}
    ok = bool(iso.get("ok")) and all(s.get("ok") for s in stacks) and all(sh.get("ok") for sh in rep.get("shares") or []) \
        and all(r.get("ok") for r in (rep.get("scratch") or {}).values())
    L.append(("✅ Everything came back." if ok else "⚠️ It came back with problems — details below.") +
             (f"  Time to recover: {_fmt_dur(timings[-1][0])}" if timings else ""))
    if len(timings) > 1:
        short = lambda w: w.split(" (")[0].split(";")[0].split(" — ")[0]  # noqa: E731
        L.append("   " + " · ".join(f"{_fmt_dur(timings[i + 1][0] - s)} {short(w)}"
                                   for i, (s, w) in enumerate(timings[:-1]) if not w.startswith("FAILED")))
    L.append("")
    L.append("🔌 Network: " + ("cut off ✅ — no internet, no LAN; only this computer reaches the VM" if iso.get("ok")
                              else "❌ NOT cut off (" + ", ".join(iso.get("leaks") or []) + ") — nothing was started"))
    L.append("📦 From: " + "; ".join(f"{s['label']} ({s.get('time', '')[:16].replace('T', ' ')})" for s in plan["sources"]))
    rsz = sum(it["size"] for it in plan["items"] if it["action"] == "restore")
    ssz = sum(it["size"] for it in plan["items"] if it["action"] == "share")
    L.append(f"   copied into the VM: {human_size(rsz)} · read-only from the backup: {human_size(ssz)}")
    for sh in rep.get("shares") or []:
        L.append(f"   {'✅' if sh.get('ok') else '❌'} {sh['target']} ← {'sync copy' if sh.get('kind') == 'sync' else 'backup'}"
                 f" ({sh.get('source', '')})" + ("" if sh.get("ok") else f": {sh.get('error', '')}"))
    try:
        imgs = (folder / "images.txt").read_text().split("\n")
        host = sum(1 for x in imgs if x.startswith("host ")); pulled = [x[7:] for x in imgs if x.startswith("pulled ")]
        miss = [x[8:] for x in imgs if x.startswith("missing ")]
        L.append(f"🐳 Images: {host} copied from this computer" + (f", {len(pulled)} downloaded (may be newer than "
                                                                   f"what you run: {', '.join(pulled)})" if pulled else "")
                 + (f", ❌ missing: {', '.join(miss)}" if miss else ""))
    except OSError:
        pass
    L.append("")
    for s in stacks:
        L.append(f"{'✅' if s.get('ok') else '⚠️'} {s['name']}" + (f" — {_fmt_dur(s['secs'])}" if s.get("secs") else "")
                 + ("   (compose file NOT in your backups)" if s.get("from_host") else ""))
        cs = s.get("containers") or []
        if cs:
            run_n = sum(1 for c in cs if c["state"] == "running" and c["health"] != "unhealthy")
            L.append(f"     containers: {run_n} of {len(cs)} running")
        for d in s.get("dbs") or []:
            if d.get("check"):
                L.append(f"     🗄 {d['service']}: " + ", ".join(f"{k} {v} tables" for k, v in d["tables"].items()))
            else:
                L.append(f"     🗄 {d['service']}: " + (f"loaded {os.path.basename(d.get('dump', ''))} ({d.get('detail')})"
                                                      if d.get("loaded") else f"❌ {d.get('detail')}"))
        im = s.get("immich")
        if im:
            L.append(f"     📷 Immich: web server {'answers ✅' if im.get('ping') else '❌ does not answer'}")
            if im.get("assets") is not None:
                L.append(f"     📷 {im['assets']:,} photos & videos in its database — " +
                         ("all files present ✅" if not im.get("missing") else f"❌ {im['missing']:,} files missing, e.g.:"))
                L += [f"          {x}" for x in im.get("missing_examples") or []]
            if im.get("oauth"):
                L.append(f"     🔑 {im['oauth']}")
            if im.get("admin_password"):
                L.append(f"     🔑 admin password for the rehearsal: {im['admin_password']}")
            elif im.get("admin_note"):
                L.append(f"     🔑 admin password couldn't be reset: {im['admin_note']}")
        for p in s.get("ports") or []:
            L.append(f"     🌐 {p['service']}: port {p['port']} → HTTP {p.get('http') or '—'}   "
                     f"(from your desktop: ssh -L {p['port']}:{DR_NET_ISO}.10:{p['port']} {getpass_user()}@"
                     f"{socket.gethostname()}  →  http://localhost:{p['port']})")
        L += [f"     • {n}" for n in s.get("notes") or []]
        for svc, lg in (s.get("logs") or {}).items():
            L.append(f"     ── last log lines of {svc}:")
            L += ["        " + x for x in lg.strip().splitlines()[-8:]]
    if "scratch" in rep:
        try:
            gst = json.loads((folder / "gateway-stats.json").read_text())
        except (OSError, ValueError):
            gst = {}
        L += ["", "🔑 Restored from scratch, in the VM, with only the repository passwords:"]
        for si, src in enumerate(plan["sources"]):
            if not any(it.get("src") == si and it["action"] == "scratch" for it in plan["items"]):
                continue
            r = (rep.get("scratch") or {}).get(str(si))
            g = gst.get(str(si), {})
            if g.get("error"):
                L.append(f"   ❌ {src['label']}: {g['error']}")
            elif not r:
                L.append(f"   ○ {src['label']}: not restored (dr-restore wasn't run for it)")
            elif not r.get("password_ok"):
                L.append(f"   ❌ {src['label']}: the password didn't open it ({r.get('tries')} tries) — check your "
                         "password sheet: in a real disaster this backup would be locked.")
            else:
                L.append(f"   {'✅' if r.get('ok') else '⚠️'} {src['label']}: {human_size(r.get('bytes') or 0)} in "
                         f"{_fmt_dur(r.get('secs') or 0)}" + (f" (restic exit code {r.get('rc')})" if not r.get("ok") else ""))
            if g:
                L.append(f"      through the read-only gateway: {human_size(g.get('bytes') or 0)} read, "
                         f"{g.get('requests', 0)} requests, {g.get('refused', 0)} attempt(s) to change the repository "
                         "refused")
    if rep.get("disabled"):
        L += ["", "⏸ Switched off in the sandbox:"] + [f"   • {x}" for x in rep["disabled"]]
    syncs = [s for s in plan.get("syncs") or [] if s.get("share")]
    if syncs or notes or rep.get("notes"):
        L += ["", "📝 Notes:"]
        L += [f"   • {s['name']} is a sync, not a backup: its copy mirrors deletions and damage, so files deleted or "
              "encrypted on the source can't be brought back from it." for s in syncs]
        L += [f"   • {n}" for n in notes + (rep.get("notes") or [])]
    L += ["", f"Log in: {folder}/rehearse.sh ssh    ·    End it: {folder}/rehearse.sh down (the VM and the restored "
              "files hold copies of your passwords)"]
    return "\n".join(L), ok


def run_dr_report(folder: Path) -> int:
    text, ok = dr_report_text(folder)
    p = folder / "report.txt"
    fd = os.open(p, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
    with os.fdopen(fd, "w") as fh:
        fh.write(text + "\n")
    print("\n" + text)
    with contextlib.suppress(Exception):
        st = load_state()
        for r in st.get("rehearsals") or []:
            if r.get("dir") == str(folder):
                r.update(last_run=time.time(), last_ok=ok)
        save_state(st)
    return 0 if ok else 1


def run_dr_auto(folder: Path) -> int:
    """The monthly rehearsal: all the way, then removed again; the report goes to 🔔 Notifications."""
    env = {**os.environ, "BM_UNATTENDED": "1"}
    subprocess.run(["bash", str(folder / "rehearse.sh"), "all"], env=env, cwd=folder,
                   stdout=open(folder / "last-run.log", "w"), stderr=subprocess.STDOUT)
    text, ok = dr_report_text(folder)
    subprocess.run(["bash", str(folder / "rehearse.sh"), "down"], env=env, cwd=folder, stdout=subprocess.DEVNULL,
                   stderr=subprocess.DEVNULL)
    state = load_state()
    send_notifications(state, f"🚑 Recovery rehearsal — {socket.gethostname()}" + ("" if ok else " (problems)"),
                       text[:3800], ok=ok, source="Recovery rehearsal")
    return 0 if ok else 1


def dr_timer_unit(slug: str) -> str:
    return f"backupmanager-rehearsal-{slug}"


def install_dr_timer(r: dict, on: bool) -> tuple[bool, str]:
    base = dr_timer_unit(dr_slug(r["name"]))
    timer = SYSTEMD_USER_DIR / f"{base}.timer"
    if not on:
        run_systemctl_user("disable", "--now", timer.name)
        timer.unlink(missing_ok=True)
        (SYSTEMD_USER_DIR / f"{base}.service").unlink(missing_ok=True)
        run_systemctl_user("daemon-reload")
        return True, "The monthly rehearsal is off."
    ok, err = install_job_script_copy()
    if not ok:
        return False, err
    py = str(VENV_PYTHON) if VENV_PYTHON.exists() else (shutil.which("python3") or sys.executable)
    SYSTEMD_USER_DIR.mkdir(parents=True, exist_ok=True)
    (SYSTEMD_USER_DIR / f"{base}.service").write_text(
        f"[Unit]\nDescription=backupmanager: monthly recovery rehearsal {r['name']}\n\n"
        f"[Service]\nType=oneshot\nExecStart={py} {CFGBAK_JOB_BIN} --dr-auto {shlex.quote(r['dir'])}\n"
        "TimeoutStartSec=6h\n")
    timer.write_text("[Unit]\nDescription=Monthly recovery rehearsal\n\n[Timer]\nOnCalendar=Sun *-*-01..07 03:23\n"
                     "Persistent=true\n\n[Install]\nWantedBy=timers.target\n")
    run_systemctl_user("daemon-reload")
    ok, out = run_systemctl_user("enable", "--now", timer.name)
    return ok, ("Every first Sunday of the month at 03:23." if ok else out)


LAB_MARKER = Path("/etc/backupmanager-lab")
LAB_MODE = False          # set by --lab (backupmanager-lab) after lab_env_ok() passed
LAB_VIEWS = {"view-home", "view-ssh", "view-remotes", "view-mounts", "view-syncs", "view-disks", "view-fstab",
             "view-zfs", "view-zfs-snap", "view-btrfs", "view-btrfs-snap", "view-restic", "view-borg",
             "view-docker", "view-modules", "view-recovery", "view-seccheck", "view-ransom", "view-cfgbak",
             "view-doctor", "view-notify", "view-logs", "view-activity", "view-findfile", "view-schedule",
             "view-osalerts", "view-diskhealth", "view-servers", "view-syncthing", "view-updates", "view-backups",
             "view-uptime", "view-debug"}

# Each task: (what to do, the page it's done on, an automatic check id — "" = you tick it yourself)
LAB_EXERCISES: list[dict] = [
    {"id": "start", "title": "Find your way around", "where": "lab-main", "intro": 'This lab is a small pretend network of throw-away virtual machines: lab-main (where you are now), lab-nas (a file server), lab-cloud (a pretend cloud) and maybe lab-desktop. Nothing here can hurt your real computer, so try things — break them, even. Every exercise is a few steps; finished steps tick themselves.',
     "tasks": [
        ("You're running backupmanager-lab on lab-main. This panel follows you: it shows what to do next, "
         "▶ Take me there opens the right page, and finished steps tick themselves.", "view-home", "started"),
        ("Open the ≡ menu (top left) and look through the categories; Ctrl+P finds any page or button by name. "
         "Then tick this step (✔).", "view-home", "")]},
    {"id": "ssh", "title": "SSH: log in to the other machines with a key", "where": "lab-main → lab-nas, lab-cloud",
     "intro": 'SSH is how one Linux computer logs in to another. A KEY is a pair of files: a private one that stays on lab-main and a public one you put on the other machine once. After that, lab-main logs in without a password — which is what backups, copies and remote checks need, because nobody is there to type it. There are two ways to tell backupmanager about a machine — type its name in, or let it search the network — and you\'ll use both.',
     "tasks": [
        ("Way 1 — type the host in yourself (lab-nas).\n"
         "  1. @@MENU:view-ssh@@. No key under 'Local SSH Keys' yet? + Generate New Key: type ed25519, keep the "
         "name id_ed25519, and just press Enter at the passphrase questions.\n"
         "  2. 🔑 Set Up Key on a Host… and type it in:  host  lab-nas   user  lab\n"
         "  3. It asks for the password ONCE:  @@LABPW@@  (the same on every lab VM).\n"
         "  4. Then it asks '☁️ Configure an rclone remote for this host?' — press Cancel this time. You'll make "
         "lab-nas's remote by hand in the next exercise (⚙️ Remote Setup), so you see both ways.",
         "view-ssh", "ssh:lab-nas"),
        ("Way 2 — let backupmanager search for the host (lab-cloud).\n"
         "  1. 🔍 Scan Network for SSH Hosts…  Range: 192.168.123.0/24 (the lab network — if another network is "
         "shown, pick this one under Network) › 🔍 Scan.\n"
         "  2. It lists every machine that runs an SSH server. Tick only the row for lab-cloud (192.168.123.12) — "
         "Enter or a click ticks it.\n"
         "  3. Log in as:  lab   › Continue to Key Setup →  and the password  @@LABPW@@  once more.\n"
         "  4. This time say yes when it asks '☁️ Configure an rclone remote for this host?': 'Create the SFTP "
         "remote automatically', Remote name:  lab-cloud  › Continue.\n"
         "From now on no password is ever needed — that's what every remote feature relies on.",
         "view-ssh", "ssh:lab-cloud"),
        ("Check: the rclone remote lab-cloud now exists — it's in the SSH page's hosts list and on "
         "@@MENU:view-remotes@@. That was the quick way to make a remote. (Pressed Cancel by mistake? Select "
         "lab-cloud in the hosts list › ☁️ Create rclone Remote for Host….)", "view-ssh", "sftp:lab-cloud")]},
    {"id": "rclone", "title": "rclone: connect three kinds of 'cloud'", "where": "lab-main",
     "intro": "rclone is the program that talks to storage somewhere else: a cloud service (Google Drive, Backblaze, "
              "Amazon S3…), another computer, or just a folder. Each place you set up is called a REMOTE — a short "
              "name, like lab-s3, that stands for 'this storage, with these login details'. Once a remote exists, "
              "every backup, sync and mount can use it by name, e.g. lab-s3:backups. The lab has pretend clouds, so "
              "you can try the three most common kinds without an account anywhere. You already made one remote "
              "the quick way (lab-cloud, in exercise 2); here you make them by hand, which works for every kind: "
              "⚙️ Remote Setup › ➕ Add a NEW remote, a name and a type, then the few details that type needs.",
     "tasks": [
        ("Remote 1 — another computer, over SSH (rclone calls this SFTP). It's how you'd back up to a NAS or a "
         "friend's server.\n"
         "  1. @@MENU:view-remotes@@ › ⚙️ Remote Setup › ➕ Add a NEW remote.\n"
         "  2. Name: lab-sftp    Storage type: sftp    › Next\n"
         "  3. At the top, 'Pick a host you've already set up' lists the hosts from exercise 2. Choose "
         "lab@lab-nas — it fills in these three for you (or type them; key_file has a 📂 Browse… button that opens "
         "your ~/.ssh folder):\n"
         "       host: lab-nas\n"
         "       user: lab\n"
         "       key_file: ~/.ssh/id_ed25519   (the key from exercise 2 — so no password is stored)\n"
         "     Leave everything else empty.\n"
         "  4. Create. A terminal shows rclone's answer — press Enter to come back.\n"
         "  5. Two questions follow, one after the other:\n"
         "       '🔐 lab-sftp: is ready. Add an encrypted folder on it too?' — choose  ✖ No — keep lab-sftp: plain\n"
         "       '🔎 Look for existing backups?' — Cancel (a new remote has nothing to find yet).\n"
         "Test it: Enter on lab-sftp in the list › 🧪 Test it. You should see '✅ It works' and what's in lab's home "
         "folder on lab-nas: hidden files such as .bashrc and .profile, and the .ssh/ folder (where exercise 2 put "
         "your key). That's lab-nas, seen through rclone. An ❌ with 'permission denied' means the key isn't set up "
         "on lab-nas — go back to exercise 2. 📂 Browse Selected Remote… lets you look around inside.", "view-remotes",
         "remote:lab-sftp"),
        ("Remote 2 — S3 object storage, the kind Amazon S3, Backblaze B2 and Wasabi sell. The lab-cloud machine "
         "runs MinIO, a small S3 server, so this one is a real S3 remote.\n"
         "  1. ⚙️ Remote Setup › ➕ Add a NEW remote.\n"
         "  2. Name: lab-s3    Storage type: s3    › Next\n"
         "  3. Provider: Minio    › Next\n"
         "  4. Fill in only these, leave everything else empty:\n"
         "       access_key_id: labadmin\n"
         "       secret_access_key: @@LABPW@@\n"
         "       endpoint: http://lab-cloud:9000\n"
         "  5. Create, then Enter to come back. It asks 'Add an encrypted folder on it too?' — that's the next "
         "step, so read it before you answer.\n"
         "MinIO already has two buckets (an S3 word for top-level folders): backups and locked — 🧪 Test it on "
         "lab-s3 shows them.",
         "view-remotes", "remote:lab-s3"),
        ("Encrypt it. Right after lab-s3 was made, the app asks 'Add an encrypted folder on it too?' — choose "
         "🔐 Yes — make 'lab-s3-crypt:'. (Missed it? Select lab-s3 in the list › 🔐 Add Encryption to Selected "
         "Remote…)\n"
         "       Name of the encrypted remote: lab-s3-crypt\n"
         "       Store the encrypted files in: a folder of its own\n"
         "       Folder name: backups/crypt\n"
         "       Passwords: Make strong ones for me   (in the lab they're simply @@LABPW@@)\n"
         "After the passwords window it asks '🔎 Look for existing backups?' — Cancel.\n"
         "What you get: a SECOND remote, lab-s3-crypt, that sits on top of lab-s3. Anything saved through it is "
         "scrambled — file contents and names — before it leaves this computer, so the cloud only ever sees "
         "gibberish. You'll see that with your own eyes in the next exercise.", "view-remotes", "crypt:lab-s3"),
        ("Remote 3 — a remote named lab-local that is really just a folder on this computer. It acts like a "
         "'cloud' without being one: handy for trying things out, and the same idea as pointing a backup at a USB "
         "drive. rclone calls this type 'alias' (another name for a folder).\n"
         "  1. ⚙️ Remote Setup › ➕ Add a NEW remote.\n"
         "  2. Name: lab-local   (that's the remote's name)    Storage type: alias    › Next\n"
         "  3. remote: /home/lab/cloud-sim   (the lab made this folder; on a lab built before Dec 2026: mkdir ~/cloud-sim in a lab-main shell first)\n"
         "  4. Create. A folder can't get an encrypted twin here, so the only question is '🔎 Look for existing "
         "backups?' — Cancel.\n"
         "Done: the Remotes page lists lab-cloud, lab-sftp, lab-s3, lab-s3-crypt and lab-local. Names you'll use "
         "from now on.", "view-remotes", "remote:lab-local")]},
    {"id": "mount", "title": "Mounts, and moving a mount point", "where": "lab-main", "intro": "Mounting makes storage look like a normal folder: open ~/cloud and you're really looking at lab-s3. Programs that only know folders can then use the cloud too.",
     "tasks": [
        ("@@MENU:view-mounts@@: mount lab-s3-crypt: at ~/cloud. Copy a file in, then look at the bucket in the MinIO console "
         "(http://192.168.123.12:9001 from your computer): only scrambled names.", "view-mounts", "mount:lab-s3"),
        ("Edit the mount and change its folder to ~/mnt/cloud. When asked, let it carry along anything that "
         "used the old folder.", "view-mounts", "mount:mnt/cloud")]},
    {"id": "zfs", "title": "ZFS: a mirrored pool from two blank disks", "where": "lab-main", "intro": 'ZFS is a way to store data that checks every block for damage and can keep two copies on two disks (a MIRROR) — if one disk dies, nothing is lost. A POOL is the set of disks; DATASETS are folders inside it with their own settings.',
     "tasks": [
        ("@@MENU:view-disks@@: find the three blank disks (serial lab-main-data1..3). Nothing to do yet — note "
         "their /dev/disk/by-id names. Tick this step.", "view-disks", ""),
        ("@@MENU:view-zfs@@: create a mirror pool 'tank' from data1 + data2 (by-id paths).", "view-zfs", "zpool:tank"),
        ("Add datasets tank/data and tank/photos (compression on), and put files in: "
         "sudo cp -r /usr/share/doc /tank/data/", "view-zfs", "zfs:tank/data")]},
    {"id": "snap", "title": "Snapshots: undo a deletion", "where": "lab-main", "intro": "A SNAPSHOT is a picture of a dataset at one moment. It takes no time and almost no space, and you can go back to it. It's not a backup (it's on the same disks), but it's the fastest undo there is.",
     "tasks": [
        ("@@MENU:view-zfs-snap@@: schedule snapshots of tank/data (hourly, keep 24) and take one now.", "view-zfs-snap",
         "snapsched"),
        ("Delete a folder in /tank/data, then get it back from the snapshot (browse it or roll back). Tick when "
         "it's back.", "view-zfs-snap", "")]},
    {"id": "usb", "title": "A pretend USB drive", "where": "lab-main", "intro": "A blank disk needs a FILESYSTEM (here ext4) before it can hold files, and a MOUNT POINT (a folder) where it appears. This is what you'd do with a real USB backup drive.",
     "tasks": [
        ("@@MENU:view-disks@@: format lab-main-data3 as ext4, label LABUSB, and mount it at /mnt/usb (by UUID, nofail — "
         "the app suggests both).", "view-disks", "ismount:/mnt/usb")]},
    {"id": "sync", "title": "Syncs: one-way and two-way", "where": "lab-main", "intro": "A SYNC makes one place look like another. One-way: changes go from A to B only. Two-way: changes on either side are copied to the other. Note that a sync copies deletions too — that's why it isn't a backup.",
     "tasks": [
        ("@@MENU:view-syncs@@: a one-way sync ~/Documents → lab-sftp:sync/docs (the lab made ~/Documents for you — put a file or two in it).", "view-syncs",
         "sync:lab-sftp"),
        ("A two-way sync (bisync) ~/shared ↔ lab-local:shared. Change a file on each side and run it.",
         "view-syncs", "bisync:lab-local")]},
    {"id": "syncthing", "title": "Syncthing: a folder that stays the same on two machines", "where": "lab-main ↔ lab-nas",
     "intro": "Syncthing keeps a folder the same on several devices, directly between them — no cloud in the middle. Each device has an ID; two devices trust each other once they know each other's ID.",
     "tasks": [
        ("@@MENU:view-syncthing@@ › ▶ Install & Start. It shows lab-main's device ID.", "view-syncthing",
         "stmain"),
        ("In the lab-nas terminal (it opened on your computer), install and start Syncthing there and let it trust "
         "lab-main:\n"
         "  sudo apt install -y syncthing\n"
         "  sudo loginctl enable-linger lab; systemctl --user enable --now syncthing; sleep 5\n"
         "  syncthing cli config devices add --device-id @@STID@@ --name lab-main\n"
         "  syncthing cli config devices @@STID@@ auto-accept-folders set true\n"
         "  syncthing cli show system | grep myID      ← lab-nas's ID, for the next step", "view-syncthing",
         "nas:syncthing cli show system >/dev/null"),
        ("➕ Share a Folder: ~/Sync with a new device — paste lab-nas's ID, name it lab-nas, keep versioning on.",
         "view-syncthing", "stshared"),
        ("Put a file in ~/Sync on lab-main — in a few seconds it's in ~/Sync on lab-nas (the terminal shows it).",
         "view-syncthing", "nas:test -n \"$(ls -A ~/Sync 2>/dev/null | grep -v '^\\.st')\""),
        ("Delete it on lab-nas (rm ~/Sync/…): it disappears on lab-main too — sync isn't backup. But versioning "
         "kept it: it's in ~/Sync/.stversions on lab-main. Tick when you've found it.", "view-syncthing", "")]},
    {"id": "desktop", "title": "A desktop computer joins (graphical)", "where": "lab-desktop — its screen opens by itself",
     "intro": 'Everything so far was done on a server. Here a normal desktop computer backs itself up to the NAS — what most people at home would do.',
     "tasks": [
        ("The lab-desktop window opened on your computer: an Xfce desktop, logged in as lab. Open the file manager, "
         "press Ctrl+L and type  sftp://lab@lab-nas/  — the NAS seen from a desktop (password  @@LABPW@@ ). "
         "Tick when you see its files.", "view-home", ""),
        ("On lab-desktop open a Terminal and run  ./backupmanager.py  (the normal version). @@MENU:view-remotes@@ › Remote Setup: "
         "an SFTP remote 'lab-sftp' to lab-nas. Then Home › 🚀 Set Up My First Backup: Documents → ☁️ lab-sftp. "
         "Run it — the lab-nas terminal shows it arrive in ~/backups.", "view-home", ""),
        ("Delete a file in ~/Documents on lab-desktop and get it back with 🔎 Find a File in Any Backup. Tick when "
         "it's back.", "view-home", "")]},
    {"id": "backup", "title": "Backups: restic to two places, borg over SSH", "where": "lab-main", "intro": 'A BACKUP keeps old versions: you can go back to how things were last week. restic and borg are two backup programs; a REPOSITORY is where one keeps its backups. Good practice: more than one place.',
     "tasks": [
        ("@@MENU:view-restic@@: back up /tank/data to /mnt/usb/restic.", "view-restic", "restic:/mnt/usb"),
        ("Add a second destination to it: lab-s3:backups/restic (🗂️ Destinations).", "view-restic",
         "restic:lab-s3"),
        ("Backup Now, then browse a snapshot and restore one file into a new folder.", "view-restic",
         "restic-ran"),
        ("@@MENU:view-borg@@: back up /etc to ssh://lab@lab-nas/home/lab/borg. Borg must be on both ends: the page "
         "offers to install it here, and on lab-nas run  sudo apt install -y borgbackup  (./lab-ssh.sh nas).",
         "view-borg", "borg:lab-nas"),
        ("Oops, a duplicate: make a second restic job of /tank/data to lab-sftp:restic-dup. Then @@MENU:view-doctor@@ › "
         "🔀 Merge All Duplicate Jobs — one job with all three destinations.", "view-doctor", "merged")]},
    {"id": "db", "title": "A database container with dumps", "where": "lab-main", "intro": "A database that's running can't simply be copied — the copy may be broken. A DUMP asks the database to write out a clean copy first; the backup then saves that.",
     "tasks": [
        ("@@MENU:view-docker@@ — say yes when it offers to install Docker and the module. Then in a shell: "
         "docker run -d --name labdb "
         "-e POSTGRES_PASSWORD=lab postgres:16", "view-docker", "docker:labdb"),
        ("Give the restic job a pre-step that dumps labdb (≡ Actions › Pre-steps). Back up.", "view-restic",
         "dbdump"),
        ("Drop something (docker exec labdb psql -U postgres -c 'create table t(x int)' … then drop it) and "
         "restore it: Enter on labdb › 🗄 Restore a database dump. Tick when it's back.", "view-docker", ""),
        ("Many programs keep a SQLite file instead (Home Assistant, Vaultwarden…). Make one: sqlite3 "
         "/tank/data/app.db \"create table notes(t); insert into notes values('hi')\" — then Pre-steps › ➕ Dump "
         "SQLite… on /tank/data/app.db: a consistent copy even while a program writes to it.", "view-restic",
         "prestep:sqlite")]},
    {"id": "deploy", "title": "Deploy to a remote system: Btrfs on lab-nas", "where": "lab-main → lab-nas",
     "intro": 'backupmanager is one file: you can copy it to another machine and run it there. A job can be copied too, so the other machine backs up to the same places.',
     "tasks": [
        ("@@MENU:view-ssh@@ › 📁 File Copy: upload ~/backupmanager.py to lab-nas.", "view-ssh", "nasfile"),
        ("Open an interactive session to lab-nas and run ./backupmanager.py there: Btrfs › make a RAID1 "
         "filesystem from lab-nas-data1 + data2, mounted at /srv/backup (read the fstab line it writes).",
         "view-ssh", "nasbtrfs"),
        ("Copy a job to another computer: Enter on the restic job › 📤 Copy this job… → send it to lab-nas.",
         "view-restic", "nas:ls ~/backupmanager-job-*.json >/dev/null 2>&1"),
        ("On lab-nas (its backupmanager): @@MENU:view-cfgbak@@ › 📥 Import a Job. It uses the same repositories — "
         "nothing new is created. Tick when it's there.", "view-cfgbak", "")]},
    {"id": "replicate", "title": "Replication: a ready-to-use ZFS copy on lab-nas", "where": "lab-main → lab-nas",
     "intro": 'REPLICATION sends a ZFS dataset to another machine and keeps it up to date, sending only what changed. The copy there is ready to use straight away.',
     "tasks": [
        ("In the lab-nas terminal: a pool from its third blank disk, and permission for user lab to receive "
         "into it (no sudo needed for replication then):\n"
         "  sudo zpool create backup /dev/disk/by-id/virtio-lab-nas-data3\n"
         "  sudo zfs allow lab create,mount,receive,destroy,snapshot,hold,release backup",
         "view-servers", "nas:zpool list -H backup >/dev/null"),
        ("@@MENU:view-servers@@ › 🔁 ZFS Replication › ➕ New: tank/data → lab-nas, dataset backup/data, every "
         "15 minutes. Then ▶ Run it now: the first run sends everything.", "view-servers",
         "nas:zfs list -H backup/data >/dev/null"),
        ("Change some files in /tank/data and ▶ Run it again — only the change travels (watch the snapshots appear "
         "in the lab-nas terminal). Unlike a backup, the copy is ready to use: on lab-nas, sudo zfs mount "
         "backup/data; ls /backup/data. Tick when you've looked.", "view-servers", "")]},
    {"id": "restserver", "title": "Your own append-only backup server", "where": "lab-main → lab-nas", "intro": "An APPEND-ONLY backup server accepts new backups but refuses to delete old ones — so ransomware on lab-main, which has the password, still can't destroy them.",
     "tasks": [
        ("@@MENU:view-servers@@ › 🏠 Set Up a restic Server: on lab@lab-nas, data /srv/restic, port 8000, "
         "append-only, and add it to your restic job.", "view-servers", "restsrv"),
        ("Backup Now — the lab-nas terminal shows the repository fill up.", "view-restic",
         "nas:sudo -n ls /srv/restic/lab-main/snapshots 2>/dev/null | grep -q ."),
        ("Now be the ransomware: in a shell on lab-main, try to delete there —\n"
         "  set -a; . ~/.config/backupmanager/secrets/rest-lab-nas-8000.env; set +a\n"
         "  restic --password-file <the job's password file> forget --keep-last 1 --prune\n"
         "The server refuses. (The password file is listed under Enter on the job › 📄 What this made.) Tick when "
         "you've seen it refuse.", "view-restic", "")]},
    {"id": "move", "title": "Things move: drives and folders", "where": "lab-main", "intro": 'Drives get new mount points and folders get renamed. Here you see how backupmanager notices and follows them instead of quietly backing up nothing.',
     "tasks": [
        ("Unmount /mnt/usb and mount it at /mnt/usb2 instead, then run the restic job: the breadcrumbs notice "
         "and offer to follow it. Tick when the job works again.", "view-restic", ""),
        ("sudo zfs rename tank/photos tank/pictures, then @@MENU:view-doctor@@: let it find where it went. Tick "
         "when done.", "view-doctor", "")]},
    {"id": "secure", "title": "Security check and an undeletable copy", "where": "lab-main", "intro": "A quick check of the usual weak spots (file permissions, passwords lying around), and a cloud copy that can't be deleted for a set time — not even by you.",
     "tasks": [
        ("@@MENU:view-seccheck@@: 🔧 Fix the Simple Ones.", "view-seccheck", "secsimple"),
        ("Try what's too strict for everyday use — safely, here: add lab-s3:locked/restic as a destination and "
         "mark it append-only (@@MENU:view-ransom@@ › Make a Cloud Copy Undeletable).", "view-ransom",
         "appendonly")]},
    {"id": "cfgbak", "title": "Back up backupmanager itself", "where": "lab-main", "intro": 'If lab-main dies, you need its settings back too — the jobs, the remotes, the passwords. Back them up somewhere else, and keep the passwords on paper.',
     "tasks": [
        ("@@MENU:view-cfgbak@@: schedule one to lab-sftp: — somewhere that isn't lab-main.", "view-cfgbak", "cfgbak"),
        ("@@MENU:view-recovery@@ › 🧾 make the disaster-recovery sheet. Copy the repository passwords to your own "
         "computer (they're under ~/.config/backupmanager).", "view-recovery", "drsheet"),
        ("🔑 @@MENU:view-recovery@@ › Printable Password Page — the other half of the sheet. Look at it, then let it "
         "delete the file.", "view-recovery", "pwpage")]},
    {"id": "faults", "title": "When things break: failures and the alerts they send", "where": "lab-main",
     "intro": 'Here you break things on purpose (💥 in the guide panel) and see what notices: the alerts, the health checks, ZFS repairing itself. Every 💥 has an Undo.',
     "tasks": [
        ("@@MENU:view-notify@@ › ⚙️ Configure: ntfy URL http://lab-cloud:8080/lab-alerts — the lab's alert inbox. "
         "Open http://192.168.123.12:8080/lab-alerts in a browser on your computer, then 🧪 Send Test.",
         "view-notify", "ntfy"),
        ("@@MENU:view-osalerts@@: turn them on (every 5 min), with the ZFS and disk-full checks.",
         "view-osalerts", "osalerts"),
        ("💥 (in this panel) › Pull out the USB drive. Run the restic job: it refuses to back up to a missing drive "
         "and the alert lands in the inbox. Then 💥 › Undo.", "view-restic", ""),
        ("💥 › A disk of the ZFS mirror dies. Within 5 minutes the inbox gets 'ZFS pool problem'; @@MENU:view-diskhealth@@ shows "
         "tank DEGRADED — and the data is all still there. Undo, and watch the pool resilver.", "view-diskhealth", ""),
        ("💥 › Silent corruption — nothing notices. @@MENU:view-diskhealth@@ › scrub tank: ZFS finds the damaged blocks and "
         "repairs them from the other half. (This is what a monthly scrub is for.)", "view-diskhealth", ""),
        ("💥 › The cloud goes offline, then Backup Now: the USB copy succeeds, lab-s3 fails, and the alert says "
         "which. Look at the Mounts page too. Undo.", "view-restic", ""),
        ("💥 › The USB drive fills up. Back up: 'no space left', and OS Error Alerts warn about the full disk. "
         "@@MENU:view-recovery@@ › 💾 When Do the Destinations Fill Up? shows it too. Undo.", "view-restic", ""),
        ("A NAS that sleeps: Pre-steps › ⏰ Wake a sleeping NAS first: lab-nas, MAC 52:54:00:b4:7a:0b. Then 💥 › "
         "lab-nas goes offline and Backup Now: it sends the wake-up, waits, and reports that lab-nas didn't come "
         "up. Undo.", "view-restic", "prestep:wake"),
        ("📈 @@MENU:view-notify@@ › ⚙️ Configure: turn on Prometheus metrics, then look at the file it writes "
         "(cat ~/.local/share/backupmanager/backupmanager.prom) — what a monitoring dashboard would read.",
         "view-notify", "prom"),
        ("Watch things like Uptime Kuma would: @@MENU:view-uptime@@ › ➕ Add a Monitor — a web page, "
         "http://lab-cloud:9000/minio/health/live, alert after 1 minute; and 🔍 Find Containers & VMs → watch labdb.",
         "view-uptime", "monitor:lab-cloud"),
        ("💥 › The cloud goes offline: about a minute later the inbox gets '🔴 … is down'. docker stop labdb does "
         "the same for the container. Undo / docker start labdb — and '🟢 … is back after …' arrives.",
         "view-uptime", ""),
        ("@@MENU:view-uptime@@ › ✅ What's Checked: untick labdb (paused, no alerts), then 📄 Health Report › Show "
         "it — monitors, backups and space in one text. Tick labdb again.", "view-uptime", ""),
        ("💥 › 🔒 Ransomware strikes /tank/data. Back up the tank job: a '🧐 Unusual backup' alert arrives (far more "
         "changed files than usual). 🔍 What changed between two backups shows the damage; ♻️ Restore the snapshot "
         "from before into a new folder and check the files are back.", "view-restic", ""),
        ("@@MENU:view-uptime@@ › 🌐 Status Web Page: it lists the ports in use here and suggests a free one. Type 22 "
         "(sshd listens there) and Save: it's refused, with the reason and a free port to use instead.",
         "view-uptime", ""),
        ("@@MENU:view-uptime@@ › 🌐 Status Web Page: switch it on (only this computer), then in a terminal: "
         "curl -u status:@@LABPW@@ http://localhost:8787/api/status — the JSON n8n or Home Assistant would read.",
         "view-uptime", "statusweb"),
        ("Apprise reaches 100+ services with one setting. Try it with the lab's inbox: Apprise URL  "
         "ntfy://lab-cloud:8080/lab-alerts  then 🧪 Send Test.", "view-notify", "apprise")]},
    {"id": "dr", "title": "Full disaster recovery", "where": "your computer → lab-main", "intro": 'The real test: lab-main is wiped, as if the disk died or it was stolen. You rebuild it from the backups, with only the recovery sheet and the passwords.',
     "tasks": [
        ("On YOUR computer, in the lab folder: ./lab-snapshot.sh before-dr", "view-home", ""),
        ("Good to know (on YOUR computer, not in the lab): @@MENU:view-rehearsal@@ does this for real — it rebuilds "
         "your own setup from your own backups in a sandbox VM cut off from your network, and checks that it works.",
         "view-home", ""),
        ("./lab-rebuild.sh main — lab-main is wiped, its disks too: a dead computer. (This window closes.)",
         "view-home", ""),
        ("On the fresh lab-main (🖥 Open lab-main), with only the recovery sheet and the passwords: restore the "
         "config backup, recreate the pool, restore the data, check that the jobs run. How long did it take — "
         "and what was missing from the sheet?", "view-cfgbak", "")]},
    {"id": "uninstall", "title": "Leave no trace: a clean uninstall", "where": "lab-main", "intro": 'backupmanager writes plain scripts, timers and cron lines. Removing it removes those — but never your backups.',
     "tasks": [
        ("@@MENU:view-updates@@ › 🧹 Uninstall…: read the script it shows, then run it (keep the settings). Every timer, script "
         "and cron line it made is gone; systemctl --user list-timers shows nothing of it.", "view-updates",
         "uninstalled"),
        ("Check that nothing you need went with it: the backups in lab-s3 and on lab-nas are all there (rclone ls "
         "lab-s3:backups | head). Start backupmanager-lab again — your jobs are still listed; saving one brings its "
         "files back. Tick when you've checked.", "view-home", "")]},
    {"id": "down", "title": "Clean up", "where": "your computer", "intro": 'Remove the lab VMs and their disks from your computer.',
     "tasks": [
        ("On your computer: 🧪 Practice Lab › 🧹 Remove the Lab (or ./lab-down.sh).", "view-home", "")]},
]
for _e in LAB_EXERCISES:
    _e["steps"] = "\n".join(f"• {t[0]}" for t in _e["tasks"]).replace("@@LABPW@@", LAB_PASSWORD) \
        .replace("@@STID@@", "<lab-main's Syncthing ID>")


LAB_NTFY_VERSION = "2.11.0"
LAB_NTFY_URL = "http://192.168.123.12:8080/lab-alerts"

# Simulated failures on lab-main (backupmanager-lab only). Every one is undone by "heal".
LAB_FAULTS = [
    ("usb-pull", "🔌 Pull out the USB drive", "lab-main-data3 disappears from the system, as if unplugged "
     "(the virtio device is unbound). Backups to /mnt/usb should refuse — the breadcrumbs notice."),
    ("disk-fail", "💀 A disk of the ZFS mirror dies", "lab-main-data2 vanishes: the pool 'tank' goes DEGRADED but "
     "keeps working on the other half. OS Error Alerts and Disk Health report it."),
    ("corrupt", "☢️ Silent corruption on a mirror disk", "64 MB of random data is written into the middle of "
     "lab-main-data2 (bit rot). Nothing notices — until a scrub finds and repairs it from the other half."),
    ("cloud-down", "☁️ The cloud goes offline", "lab-main can't reach MinIO (port 9000 on lab-cloud is blocked). "
     "Mounts hang or fail, the lab-s3 destination fails, overdue alerts follow. (Alerts on lab-cloud still work.)"),
    ("nas-down", "🖥 lab-nas goes offline", "Everything to lab-nas is blocked: SFTP syncs, borg over SSH and the "
     "config backup fail."),
    ("disk-full", "🧱 The USB drive fills up", "/mnt/usb is filled to the last megabyte. The next backup there fails "
     "with 'no space left'; OS Error Alerts warn about the full disk."),
    ("ransom", "🔒 Ransomware strikes /tank/data", "Every file in /tank/data is overwritten with random bytes and "
     "renamed *.locked, plus a ransom note — like the real thing. The next backup is 🧐 unusual (far more changed "
     "files and data): an alert says so. 🩹 Undo can't reverse it — restoring from a backup is the exercise."),
    ("heal", "🩹 Undo every simulated failure", "Plugs the disks back in, unblocks lab-cloud and lab-nas, deletes the "
     "fill file, brings the pool back (zpool online + clear) and mounts everything in fstab again."),
]

LAB_FAULT_SH = r'''#!/usr/bin/env bash
# backupmanager-lab: simulated failures on lab-main. Usage: lab-fault ACTION  (see LAB_FAULTS)
set -uo pipefail
[[ -f /etc/backupmanager-lab && "$(hostname)" == lab-main ]] || { echo "Only on the practice lab's lab-main."; exit 2; }
STATE=/run/bmlab-faults; mkdir -p "$STATE"
devof() {   # virtio device + block name of a lab disk, by serial
    for b in /sys/block/vd*; do
        [[ "$(cat "$b/serial" 2>/dev/null)" == "$1" ]] || continue
        echo "$(basename "$(readlink -f "$b/device")") $(basename "$b")"; return 0
    done; return 1
}
pull() {
    local s=$1 dv blk; read -r dv blk < <(devof "$s") || { echo "$s is already gone."; return 0; }
    { echo "$dv"; lsblk -nro MOUNTPOINT "/dev/$blk" | grep -v '^$'; } > "$STATE/unbound-$s"
    sync; echo "$dv" > /sys/bus/virtio/drivers/virtio_blk/unbind && echo "$s (/dev/$blk) pulled out."
}
block() { iptables -I OUTPUT -d "$1" $2 -m comment --comment bmlab -j REJECT && echo "$1 ${2:-} blocked."; }
case "${1:-}" in
    usb-pull)  pull lab-main-data3 ;;
    disk-fail) pull lab-main-data2 ;;
    corrupt)
        d=/dev/disk/by-id/virtio-lab-main-data2
        [[ -e $d ]] || { echo "lab-main-data2 isn't there (heal first)."; exit 1; }
        dd if=/dev/urandom of="$d" bs=1M seek=256 count=64 conv=notrunc,fsync status=none && \
            echo "64 MB of garbage written into lab-main-data2. Run a scrub to see ZFS find and fix it." ;;
    cloud-down) block 192.168.123.12 "-p tcp --dport 9000" ;;
    nas-down)   block 192.168.123.11 "" ;;
    disk-full)
        mountpoint -q /mnt/usb || { echo "/mnt/usb isn't mounted."; exit 1; }
        fallocate -l "$(( $(df -B1 --output=avail /mnt/usb | tail -1) - 1048576 ))" /mnt/usb/.bmlab-fill 2>/dev/null || \
            dd if=/dev/zero of=/mnt/usb/.bmlab-fill bs=1M status=none
        df -h /mnt/usb | tail -1 ;;
    heal)
        for f in "$STATE"/unbound-*; do
            [[ -f $f ]] || continue
            tail -n +2 "$f" | while read -r m; do umount -l "$m" 2>/dev/null; done   # the stale mount of the 'yanked' drive
            head -1 "$f" > /sys/bus/virtio/drivers/virtio_blk/bind 2>/dev/null; rm -f "$f"
            echo "${f##*/unbound-} plugged back in."
        done
        while iptables -S OUTPUT | grep -q 'bmlab'; do
            iptables -S OUTPUT | grep bmlab | head -1 | sed 's/^-A/-D/' | xargs iptables
        done; echo "lab-cloud and lab-nas reachable again."
        rm -f /mnt/usb/.bmlab-fill
        sleep 2; udevadm settle
        if command -v zpool >/dev/null && zpool list tank >/dev/null 2>&1; then
            zpool online tank /dev/disk/by-id/virtio-lab-main-data2 2>/dev/null
            zpool clear tank; zpool status -x tank
        fi
        mount -a 2>/dev/null; echo "Done." ;;
    ransom)
        [[ -d /tank/data ]] || { echo "/tank/data isn't there."; exit 1; }
        n=0
        while IFS= read -r -d '' f; do
            sz=$(stat -c %s "$f"); head -c "$(( sz > 0 ? sz : 16 ))" /dev/urandom > "$f.locked" && rm -f "$f"; n=$((n+1))
        done < <(find /tank/data -type f ! -name '*.locked' ! -name 'READ_ME_TO_RESTORE.txt' -print0)
        echo "Your files are encrypted. (Practice lab — restore them from a backup.)" > /tank/data/READ_ME_TO_RESTORE.txt
        echo "$n files 'encrypted' in /tank/data. Back up now to see the 🧐 unusual-backup alert, then restore." ;;
    status)
        ls "$STATE" 2>/dev/null | sed 's/^unbound-/pulled out: /'
        iptables -S OUTPUT | grep bmlab | sed 's/^/blocked: /'
        [[ -f /mnt/usb/.bmlab-fill ]] && echo "USB drive filled up" ;;
    *) echo "usage: lab-fault usb-pull|disk-fail|corrupt|cloud-down|nas-down|disk-full|ransom|heal|status"; exit 1 ;;
esac
'''


def lab_fault_run(action: str) -> tuple[bool, str]:
    """Run a simulated failure on lab-main. Refuses anywhere else (lab mode, VM + marker, host name)."""
    ok, why = lab_env_ok()
    if not (LAB_MODE and ok and socket.gethostname().split(".")[0] == "lab-main"):
        return False, f"Simulated failures only run in backupmanager-lab on lab-main ({why})."
    if action not in {a for a, _t, _d in LAB_FAULTS} | {"status"}:
        return False, f"Unknown failure: {action}"
    try:
        r = subprocess.run(["sudo", "-n", "bash", "-c", LAB_FAULT_SH, "lab-fault", action], capture_output=True,
                           text=True, timeout=120)
        return r.returncode == 0, (r.stdout + r.stderr).strip() or "Done."
    except (OSError, subprocess.TimeoutExpired) as e:
        return False, str(e)



LAB_PROGRESS = CONFIG_DIR / "lab-progress.json"    # written by backupmanager-lab on lab-main, read by lab-guide.py

# Extra windows per exercise, opened on YOUR computer by lab-guide.py and closed when you move on:
# terminals: (lab VM, command shown in it — Ctrl+C gives a normal shell), gui: the desktop VM's screen
LAB_PHASE_WINDOWS: dict[str, dict] = {
    "ssh": {"terminals": [("nas", "echo 'This is lab-nas. Your key from lab-main appears here when you set it up:'; "
                                  "watch -n2 cat ~/.ssh/authorized_keys")]},
    "rclone": {"terminals": [("nas", "echo 'lab-nas: files written through the lab-sftp remote show up here'; "
                                     "watch -n3 'ls -la ~'")]},
    "sync": {"terminals": [("nas", "watch -n2 'tree -a -L 3 ~/sync 2>/dev/null || echo waiting for the first sync…'")]},
    "desktop": {"gui": True, "terminals": [("nas", "watch -n3 'tree -L 2 ~/backups 2>/dev/null || "
                                                   "echo waiting for the desktop backup…'")]},
    "backup": {"terminals": [("nas", "watch -n5 'du -sh ~/borg 2>/dev/null || echo no borg repository yet'")]},
    "deploy": {"terminals": [("nas", "echo 'lab-nas — its blank disks:'; lsblk -o NAME,SIZE,SERIAL,FSTYPE,MOUNTPOINT")]},
    "syncthing": {"terminals": [("nas", "echo 'lab-nas — type the Syncthing commands from the instructions here "
                                        "(Ctrl+C stops the file watch below first).'; watch -n3 'ls -la ~/Sync 2>/dev/null "
                                        "|| echo no ~/Sync here yet'")]},
    "replicate": {"terminals": [("nas", "echo 'lab-nas — make the pool here first (Ctrl+C, then the commands), "
                                        "then watch the replicas arrive:'; watch -n3 'zfs list -t all -r backup "
                                        "2>/dev/null || echo no pool named backup yet'")]},
    "restserver": {"terminals": [("nas", "watch -n3 'sudo du -sh /srv/restic/* 2>/dev/null || "
                                         "echo waiting for the first backup to the rest-server…'")]},
    "faults": {"terminals": [("main", "echo 'lab-main — pool and drives, live:'; "
                                      "watch -n3 'zpool status -x; echo; lsblk -o NAME,SIZE,SERIAL,MOUNTPOINT'")]},
}

LAB_TERM_SRC = r'''
def term_cmd(title, argv):
    """A new terminal window running argv (None if there's no graphical session or no terminal program)."""
    import os, shutil
    if not (os.environ.get("DISPLAY") or os.environ.get("WAYLAND_DISPLAY")):
        return None
    de = (os.environ.get("XDG_CURRENT_DESKTOP") or "").lower()
    order = ["kitty", "alacritty", "foot", "wezterm", "konsole", "xfce4-terminal", "mate-terminal",
             "gnome-terminal", "xterm", "x-terminal-emulator"]
    for want, first in (("gnome", "gnome-terminal"), ("kde", "konsole"), ("xfce", "xfce4-terminal"),
                        ("mate", "mate-terminal")):
        if want in de:
            order.remove(first)
            order.insert(0, first)
    t = {"kitty": ["kitty", "--title", title], "alacritty": ["alacritty", "--title", title, "-e"],
         "foot": ["foot", "--title", title], "wezterm": ["wezterm", "start", "--"],
         "konsole": ["konsole", "-p", "tabtitle=" + title, "-e"],
         "xfce4-terminal": ["xfce4-terminal", "--disable-server", "--title=" + title, "-x"],
         "mate-terminal": ["mate-terminal", "--disable-factory", "--title=" + title, "-x"],
         "gnome-terminal": ["gnome-terminal", "--wait", "--title=" + title, "--"],
         "xterm": ["xterm", "-T", title, "-e"], "x-terminal-emulator": ["x-terminal-emulator", "-T", title, "-e"]}
    for name in order:
        if shutil.which(name):
            return t[name] + list(argv)
    return None
'''
exec(LAB_TERM_SRC)   # defines term_cmd() here too (the same code goes into lab-guide.py)


def lab_guide_py() -> str:
    ips = {n: f"{LAB_NET}.{ip}" for n, ip, _d in LAB_ALL_VMS}
    return ('#!/usr/bin/env python3\n'
            '"""backupmanager practice lab — the instructions window.\n\n'
            'Runs on YOUR computer next to the lab. It follows backupmanager-lab on lab-main, shows the current step,\n'
            'and opens (and closes again) the extra windows a phase needs: SSH terminals to the other lab VMs and the\n'
            'desktop VM\'s screen. Ctrl+C closes it and every window it opened."""\n'
            'import json, os, shutil, signal, subprocess, sys, textwrap, time\n'
            + LAB_TERM_SRC + '\n'
            f'IPS = {json.dumps(ips)}\n'
            f'PROGRESS = "~/.config/backupmanager/{LAB_PROGRESS.name}"\n' + r'''
HERE = os.path.dirname(os.path.abspath(__file__))
SSH = ["ssh", "-i", os.path.join(HERE, "id_lab"), "-o", "UserKnownHostsFile=" + os.path.join(HERE, "known_hosts"),
       "-o", "StrictHostKeyChecking=accept-new", "-o", "ConnectTimeout=5"]
windows = {}     # key -> Popen


def fetch():
    try:
        r = subprocess.run(SSH + ["-o", "BatchMode=yes", "lab@" + IPS["main"], "cat " + PROGRESS],
                           capture_output=True, text=True, timeout=20)
        return json.loads(r.stdout) if r.returncode == 0 and r.stdout.strip() else None
    except (OSError, subprocess.TimeoutExpired, ValueError):
        return None


def close(key):
    p = windows.pop(key, None)
    if p and p.poll() is None:
        try:
            os.killpg(p.pid, signal.SIGTERM)
        except OSError:
            pass


def open_window(key, argv):
    try:
        windows[key] = subprocess.Popen(argv, start_new_session=True, stdout=subprocess.DEVNULL,
                                        stderr=subprocess.DEVNULL)
    except OSError:
        pass


def sync_windows(p, notes):
    want = {}
    for host, cmd in p.get("terminals") or []:
        if host not in IPS:
            continue
        argv = term_cmd("lab-" + host + " (lab guide)", SSH + ["-t", "lab@" + IPS[host],
                                                                (cmd + "; " if cmd else "") + "exec bash -l"])
        if argv is None:
            notes.append("In another terminal:  " + os.path.join(HERE, "lab-ssh.sh") + " " + host)
            continue
        want["ssh:" + host + ":" + cmd] = argv
    if p.get("gui"):
        if shutil.which("virt-viewer") and (os.environ.get("DISPLAY") or os.environ.get("WAYLAND_DISPLAY")):
            subprocess.run(["virsh", "-c", "qemu:///system", "start", "lab-desktop"], capture_output=True)
            want["gui"] = ["virt-viewer", "-c", "qemu:///system", "--wait", "--reconnect", "lab-desktop"]
        else:
            notes.append("The desktop VM: open it with  virt-viewer -c qemu:///system lab-desktop  "
                         "(or virt-manager)")
    for key in list(windows):          # this phase is over: close what it opened
        if key not in want:
            close(key)
    for key, argv in want.items():     # (a window you closed yourself stays closed until the next phase)
        if key not in windows:
            open_window(key, argv)


def draw(p, notes):
    w = max(40, shutil.get_terminal_size().columns - 2)
    out = ["\033[2J\033[H"]
    if not p:
        out.append("🧪 backupmanager practice lab\n\nWaiting for backupmanager-lab on lab-main…\n"
                   "(start it with 🖥 Open lab-main, or ./lab-ssh.sh main backupmanager-lab)")
    else:
        out.append("\033[1m🧪 Lab %d/%d: %s\033[0m\n" % (p["pos"] + 1, p["total"], p["title"]))
        out.append("\033[2m%s\033[0m\n\n" % p.get("where", ""))
        if p.get("intro"):
            out.append("%s\n\n" % p["intro"])
        for st in p.get("steps", []):
            mark = "✅" if st["done"] else ("👉" if st["current"] else "⬜")
            body = textwrap.fill(st["text"], w - 4, subsequent_indent="    ")
            out.append(("\033[1m" if st["current"] else "") + mark + " " + body + "\033[0m\n\n")
        if p.get("finished"):
            out.append("\033[32mThis exercise is finished — ▶▶ in backupmanager-lab for the next one.\033[0m\n\n")
        opened = [k.split(":")[1] for k in windows if k.startswith("ssh:")] + (["desktop screen"] if "gui" in windows else [])
        if opened:
            out.append("\033[2mOpen for this exercise: " + ", ".join("lab-" + o if o != "desktop screen" else o
                                                                     for o in opened) + " — closed when you move on.\033[0m\n")
    for n in notes:
        out.append("\n" + textwrap.fill(n, w) + "\n")
    out.append("\n\033[2mCtrl+C closes this window and the ones it opened.\033[0m")
    sys.stdout.write("".join(out))
    sys.stdout.flush()


def main():
    last = None
    try:
        while True:
            p = fetch()
            notes = []
            if p:
                sync_windows(p, notes)
            key = json.dumps(p, sort_keys=True) + "|".join(notes) + str(sorted(windows))
            if key != last:
                draw(p, notes)
                last = key
            time.sleep(2)
    except KeyboardInterrupt:
        pass
    finally:
        for k in list(windows):
            close(k)


if __name__ == "__main__":
    main()
''')


LAB_PW_FILE = Path("/etc/backupmanager-lab-password")   # lab VMs only: the throw-away lab password, for the steps


def lab_password() -> str:
    try:
        return LAB_PW_FILE.read_text().strip() if LAB_MARKER.exists() else ""
    except OSError:
        return ""


def lab_or_random(n: int = 24) -> str:
    """A new password: inside the practice lab, simply the lab password (easy to type, nothing real to protect);
    everywhere else a strong random one."""
    return (lab_password() if LAB_MODE else "") or secrets.token_urlsafe(n)


_LAB_STID = {"id": ""}   # lab-main's Syncthing device ID, once it's running (filled in by the guide's checks)


def menu_path(view_id: str) -> str:
    """Where a page is in the menu right now, e.g. '🧰 Backup Tools › Restic' — so texts that point at a page
    (the lab's steps) follow the menu whenever it changes."""
    cats = dict((c, l) for l, c in MENU_CATEGORIES)
    for cat, items in CATEGORY_UTILITIES.items():
        for label, v in items:
            if v == view_id:
                return f"{cats.get(cat, cat)} › {label.split(':')[0].split(' (')[0]}"
    return SUB_VIEW_LABELS.get(view_id, view_id)


def menu_paths_in(text: str) -> str:
    return re.sub(r"@@MENU:(view-[a-z0-9-]+)@@", lambda m: menu_path(m.group(1)), text)


def lab_text(text: str) -> str:
    """A step's text with the menu paths of today's menu, the lab password (a throw-away lab password, shown on
    purpose) and lab-main's Syncthing ID filled in."""
    text = menu_paths_in(text)
    return (text.replace("@@LABPW@@", lab_password() or "(in the lab folder on your computer: lab-password)")
            .replace("@@STID@@", _LAB_STID["id"] or "<lab-main's ID — ▶ Install & Start Syncthing first>"))


def lab_has_desktop() -> bool:
    try:
        return "desktop=1" in LAB_MARKER.read_text()
    except OSError:
        return False



def lab_env_ok() -> tuple[bool, str]:
    """backupmanager-lab only runs inside a practice-lab VM: a virtual machine (not a container, not real
    hardware) that carries the lab marker. Both must be true; there's no override."""
    virt = ""
    if shutil.which("systemd-detect-virt"):
        try:
            r = subprocess.run(["systemd-detect-virt", "--vm"], capture_output=True, text=True, timeout=10)
            virt = r.stdout.strip() if r.returncode == 0 else ""
        except (OSError, subprocess.TimeoutExpired):
            virt = ""
    if not virt:
        try:
            flags = "hypervisor" in Path("/proc/cpuinfo").read_text()
        except OSError:
            flags = False
        try:
            vendor = (Path("/sys/class/dmi/id/sys_vendor").read_text() + " " +
                      Path("/sys/class/dmi/id/product_name").read_text()).lower()
        except OSError:
            vendor = ""
        if flags and any(v in vendor for v in ("qemu", "kvm", "innotek", "virtualbox", "vmware", "microsoft",
                                                "xen", "parallels", "bochs", "red hat", "proxmox")):
            virt = vendor.split()[0]
    if not virt or virt == "none":
        return False, "this isn't a virtual machine (real hardware, or a container)"
    if not LAB_MARKER.exists():
        return False, (f"this virtual machine isn't a practice-lab VM ({LAB_MARKER} is missing — the lab's own "
                       "VMs have it; for a VM you made by hand see README-LAB.md)")
    return True, f"practice-lab VM ({virt}, {(LAB_MARKER.read_text().split() or ['lab'])[0]})"


def lab_check(cid: str, state: dict) -> bool:
    """Has this lab step been done? (Only reads — never changes anything.)"""
    def ssh_ok(host: str, cmd: str = "true") -> bool:
        return _run_quiet(["ssh", "-o", "BatchMode=yes", "-o", "ConnectTimeout=4", "-o",
                           "StrictHostKeyChecking=accept-new", f"lab@{host}", cmd], timeout=15)[0] == 0
    kind, _s, arg = cid.partition(":")
    try:
        if kind == "started":
            return True
        if kind == "ssh":
            return ssh_ok(arg)
        if kind == "remote":
            return arg in {r["name"] for r in get_rclone_remotes_detailed()}
        if kind == "crypt":
            return any(t.startswith(arg + ":") for t in crypt_wrappers().values())
        if kind == "sftp":     # an SFTP remote to this lab VM, whatever it was named
            ip = f"{LAB_NET}.{dict((n, i) for n, i, _d in LAB_ALL_VMS).get(arg.removeprefix('lab-'), '')}"
            return any(c.get("type") == "sftp" and c.get("host") in (arg, ip) for c in rclone_config_dump().values())
        if kind == "mount":
            return any(arg in (m.get("remote", "") + " " + m.get("mount_point", "")) for m in state.get("mounts", []))
        if kind == "zpool":
            return arg in _run_quiet(["zpool", "list", "-H", "-o", "name"], timeout=15)[1].split()
        if kind == "zfs":
            return _run_quiet(["zfs", "list", "-H", arg], timeout=15)[0] == 0
        if kind == "snapsched":
            return bool(state.get("snapshot_jobs"))
        if kind == "ismount":
            return os.path.ismount(arg)
        if kind in ("sync", "bisync"):
            return any(any(arg in d for d in sync_dests(j)) and (kind == "sync" or j.get("mode") == "bisync")
                       for j in state.get("syncs", []))
        if kind == "restic":
            return any(any(arg in r["repo"] for r in restic_repos(j)) for j in state.get("restic_jobs", []))
        if kind == "restic-ran":
            return any(last_backup_results("restic", j)["last_success"] for j in state.get("restic_jobs", []))
        if kind == "borg":
            return any(j.get("engine") == "borg" and arg in j.get("repo", "") for j in state.get("backup_jobs", []))
        if kind == "docker":
            return arg in _run_quiet(["docker", "ps", "--format", "{{.Names}}"], timeout=15)[1].split()
        if kind == "dbdump":
            return bool(db_dump_steps(state))
        if kind == "nasfile":
            return ssh_ok("lab-nas", "test -f ~/backupmanager.py")
        if kind == "nasbtrfs":
            return ssh_ok("lab-nas", "findmnt -n -t btrfs /srv/backup >/dev/null")
        if kind == "secsimple":
            return not any(r["action"].split(":")[0] in SEC_SAFE_ACTIONS for r in sec_checks(state))
        if kind == "appendonly":
            return any(r.get("append_only") for j in state.get("restic_jobs", []) for r in restic_repos(j))
        if kind == "cfgbak":
            return bool(state.get("cfgbak_jobs"))
        if kind == "nas":
            return ssh_ok("lab-nas", arg)
        if kind == "stmain":
            return bool(syncthing_status().get("id"))
        if kind == "stshared":
            st = syncthing_status()
            return any(any(d.get("deviceID") != st["id"] for d in f.get("devices") or []) for f in st["folders"])
        if kind == "restsrv":
            return bool(state.get("rest_servers"))
        if kind == "merged":
            tank = [j for j in state.get("restic_jobs", []) if any("/tank/data" in x for x in job_sources(j))]
            return len(tank) == 1 and len(restic_repos(tank[0])) >= 3
        if kind == "prestep":
            return any(st.get("type") == arg for _k, j in all_jobs(state) for st in j.get("pre_steps") or [])
        if kind == "monitor":
            return any(arg in m.get("target", "") for m in state.get("monitors", []))
        if kind == "prom":
            return Path(os.path.expanduser(notify_cfg(state).get("prom_path") or str(PROM_FILE))).exists()
        if kind == "apprise":
            return bool(notify_secrets().get("apprise_urls"))
        if kind == "statusweb":
            return bool(status_cfg(state)["enabled"])
        if kind == "pwpage":
            return bool(state.get("pw_page_made"))
        if kind == "uninstalled":
            return not uninstall_plan(state)["user_units"]
        if kind == "ntfy":
            return any(h in notify_cfg(state).get("ntfy_url", "") for h in ("lab-cloud", "192.168.123.12"))
        if kind == "osalerts":
            return bool(os_alerts_settings(state).get("enabled"))
        if kind == "drsheet":
            return bool(list(Path.home().glob("backupmanager-recovery-sheet-*.html")))
    except Exception:  # noqa: BLE001
        return False
    return False


def lab_readme(distro: str = "ubuntu") -> str:
    pk = " ".join(LAB_PACKAGES[distro])
    ex = "\n\n".join(f"### {i + 1}. {e['title']}  _( {e['where']} )_\n\n" +
                     (f"_{e['intro']}_\n\n" if e.get("intro") else "") + menu_paths_in(e["steps"])
                     for i, e in enumerate(LAB_EXERCISES))
    return f"""# backupmanager practice lab

Three throw-away virtual machines to learn on — nothing here touches your real computer's disks, cloud
accounts or backups.

| VM | address | extra blank disks | for |
|---|---|---|---|
| lab-main | {LAB_NET}.10 | 3 | the 'new computer' you set up from scratch (ZFS mirror + a pretend USB drive) |
| lab-nas | {LAB_NET}.11 | 2 | a second computer: SSH, Btrfs RAID1, borg and SFTP target |
| lab-desktop (optional) | {LAB_NET}.13 | – | a graphical client computer (Xfce); its screen opens in its exercise |
| lab-cloud | {LAB_NET}.12 | 1 | the pretend cloud: MinIO (S3), buckets `backups` and `locked` (Object Lock); and the alert inbox (ntfy, http://{LAB_NET}.12:8080/lab-alerts) |

User `lab` on every VM. One simple password for everything in the lab: the one in `lab-password` (`backuplab123` for labs built from 2026.12.07 on). The SSH key is in `id_lab`.

## Prerequisites (libvirt / KVM)

- Debian / Ubuntu: `sudo apt install qemu-system-x86 qemu-utils libvirt-daemon-system virtinst`
- Fedora: `sudo dnf install @virtualization`
- Arch: `sudo pacman -S qemu-full libvirt virt-install dnsmasq` then `sudo systemctl enable --now libvirtd`
- Then: `sudo usermod -aG libvirt $USER`, log out and back in.
- About 8 GB RAM free (3 × 2 GB) and 40 GB disk (the disks are thin — they grow as used).

## Build, use, remove

    ./lab-up.sh            # builds the lab (downloads the image once); safe to run again
    ./lab-ssh.sh main      # log in (also: nas, cloud)
    ./lab-snapshot.sh NAME # snapshot all three; --revert NAME, --list
    ./lab-rebuild.sh main  # wipe one VM back to blank (the disaster drill)
    ./lab-down.sh          # remove everything (--all: also the downloaded image)
    python3 lab-guide.py   # the instructions window (🖥 Open lab-main starts it for you)

`lab-guide.py` runs on your computer next to the lab: it shows the step you're on in backupmanager-lab, and opens
the windows each phase needs — a terminal on lab-nas while you set up SSH, SFTP, syncs and backups to it, the
desktop VM's screen for the desktop exercise — and closes them again when you move on.

## Without libvirt (VirtualBox, Proxmox, VMware, Hyper-V, UTM…)

1. Make a private network (VirtualBox: NAT Network; Proxmox: a Linux bridge with NAT) and give the VMs the
   addresses above (static, or DHCP reservations).
2. Create three VMs from the {LAB_IMAGES[distro][0]} server installer: 2 vCPU, 2 GB RAM, a 20 GB system disk,
   plus 3 / 2 / 1 extra 5 GB blank disks as in the table. Create the user `lab` with sudo and SSH enabled.
3. On lab-main and lab-nas: `sudo apt install {pk}` and add the three addresses to /etc/hosts.
4. On lab-cloud, install MinIO — the steps are in `user-data-cloud.yaml` (the `runcmd` part, run them with
   sudo; put the `write_files` contents in place first).
5. Copy backupmanager.py to lab-main, and mark the three VMs as lab VMs — the guided version refuses to start
   anywhere else:
       echo lab-main | sudo tee /etc/backupmanager-lab      (lab-nas / lab-cloud on the others)
       printf '#!/bin/sh\nexec "$HOME/backupmanager.py" --lab "$@"\n' | sudo tee /usr/local/bin/backupmanager-lab
       sudo chmod 755 /usr/local/bin/backupmanager-lab
   Then start it on lab-main with `backupmanager-lab`. Take a VM snapshot of all three before the
   disaster-recovery exercise.

The cloud-init files (`user-data-*.yaml`) are the exact recipe — they're readable on their own.

## Exercises

On lab-main, run **`backupmanager-lab`** — the guided version of backupmanager (the same program, started
with `--lab`). A panel on the right walks you through these steps one by one, takes you to the right page,
and ticks steps off by checking that they're really done. It shows only the pages the exercises use, and it
refuses to start anywhere but a practice-lab VM (a virtual machine with /etc/backupmanager-lab), so nothing
it teaches — formatting disks, building pools, wiping a machine — can reach a real computer.

{ex}
"""


