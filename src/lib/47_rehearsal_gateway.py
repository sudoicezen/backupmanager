# --- 🔑 restore from scratch: a READ-ONLY gateway to your real repositories (your logins stay on this computer) ---
DR_VM_PORT = 8900      # in the VM: rest:http://127.0.0.1:8900+N/ (an ssh tunnel from this computer)



# Moving one restored item into the rehearsal's tree (as root when the stage is root's): each end is entered with
# cd -P and checked to really be inside its folder, then held open — the move goes by the held folders, so a link
# swapped in afterwards can't aim it elsewhere (no check-then-act window). Never into an existing folder (-T).
DR_MOVE_BASH = r"""
inside() { case "$1/" in "$2"/*) return 0 ;; esac; return 1; }
cd -P -- "$1" 2>/dev/null && inside "$(pwd -P)" "$3" || exit 3
exec 3<. || exit 3
cd -P -- "$4" 2>/dev/null && inside "$(pwd -P)" "$6" || exit 3
[ -L "/proc/self/fd/3/$2" ] && exit 3
exec mv -T -- "./$5" "/proc/self/fd/3/$2"
"""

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
            if n and n.isdecimal():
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
        repo = ctx.get("repo_id") or (ctx.get("env") or {}).get("RESTIC_REPOSITORY") or ctx["repo"]   # (with its login)
        target, renv, url = dr_rclone_target(repo, {**os.environ, **(ctx.get("env") or {})})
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


def dr_compose_refs(text: str) -> list[str]:
    """The files a compose file can't be read without: what it names under env_file, include and extends."""
    out: list[str] = []

    def add(v: str) -> None:
        v = re.sub(r"\s+#.*$", "", v.strip()).strip()
        for x in v.strip("[]").split(",") if v.startswith("[") else [v]:
            x = re.sub(r"^\{?\s*(?:path|file)\s*:\s*", "", x.strip()).strip("{} ").strip("\"'")
            if x and "$" not in x and "://" not in x and not re.match(r"[\w-]+\s*:(\s|$)", x) and x not in out:
                out.append(x)
    key, depth = "", -1
    for line in text.splitlines():
        if not line.strip() or line.lstrip().startswith("#"):
            continue
        ind = len(line) - len(line.lstrip())
        if key and (ind > depth or (ind == depth and line.lstrip().startswith("-"))):
            m = re.match(r"\s*(?:-\s*)?(path|file|env_file)\s*:\s*(.+)$", line)
            if m:
                add(m.group(2))
            elif key != "extends" and re.match(r"\s*-\s+", line):
                add(re.sub(r"^\s*-\s+", "", line))
            continue
        key = ""
        m = re.match(r"\s*(env_file|include|extends)\s*:\s*(.*)$", line)
        if m and re.sub(r"#.*$", "", m.group(2)).strip():
            rest = m.group(2).strip()
            if m.group(1) != "extends":
                add(rest)
            elif f := re.search(r"\bfile\s*:\s*([^,}]+)", rest):
                add(f.group(1))
        elif m:
            key, depth = m.group(1), ind
    return out


def dr_compose_files(st: dict, read) -> list[tuple[str, str]]:
    """[(path, text)] of everything docker compose reads for one stack: its file, its .env, and the files those name.
    read(path) → its text, or None (not in the backup)."""
    out: dict[str, str] = {}
    todo, seen = [st["file"], st["dir"] + "/.env"], set()
    while todo and len(seen) < 60:
        f = os.path.normpath(todo.pop(0))
        if f in seen:
            continue
        seen.add(f)
        text = read(f)
        if text is None or len(text) > 1 << 20:
            continue
        out[f] = text
        if f.endswith((".yml", ".yaml")):
            here = os.path.dirname(f)
            todo += [os.path.join(here, x) for x in dr_compose_refs(text)] + [here + "/.env"]
    return list(out.items())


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

    def there(p: Path) -> bool:
        # (restored by root with its own permissions: perhaps in a folder you can't look into)
        try:
            os.lstat(p)
            return True
        except (FileNotFoundError, NotADirectoryError):
            return False
        except OSError:
            return (stage / ".root").exists() and \
                subprocess.run(_dr_sudo() + ["test", "-e", str(p), "-o", "-L", str(p)]).returncode == 0
    for si, src in enumerate(plan["sources"]):
        ctx = dr_ctx(state, src)
        if not ctx:
            notes.append(f"❌ {src['label']}: that job doesn't exist any more")
            rc_all = 1
            continue
        items = [it for it in plan["items"] if it.get("src") == si]
        rest = [it for it in items if it["action"] == "restore"]
        if plan.get("mode") == "scratch" and ctx["kind"] == "restic":
            def hint(f: str, ctx=ctx, items=items, src=src) -> str | None:
                sp = dr_unmap(f, ctx.get("maps") or [])
                if any(it["action"] == "scratch" and (sp == it["path"] or sp.startswith(it["path"].rstrip("/") + "/"))
                       for it in items):
                    return dr_read(ctx, {"id": src["snap_id"]}, sp)
                return None
            for st in plan.get("stacks") or []:
                for real, txt in dr_compose_files(st, hint):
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
                fh.write("\n".join(restic_include_line(p) for p in incl) + "\n")
            os.chmod(lst, 0o644)
            cmd = restic_ctx_cmd(ctx, "--no-lock", "restore", src["snap_id"], "--target", str(restore), "--include-file",
                                 lst) if restic_version() >= (0, 17, 0) else \
                restic_ctx_cmd(ctx, "--no-lock", "restore", src["snap_id"], "--target", str(restore),
                               *[a for p in incl for a in ("--include", restic_literal(p))])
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
                    rc_all = 1
        maps = ctx.get("maps") or []
        gone = []
        for it in items:
            if it.get("more") and it["action"] in ("restore", "scratch"):
                notes.append(f"⚠️ {it['path']}: {it['more']} more files lie directly in it than a rehearsal can name one by one — "
                             "those were left out here (they are in the backup)")
        for it in rest:
            for p in it.get("files_only") or [it["path"]]:
                got = restore / p.lstrip("/")
                dest = tree / dr_target(p, maps).lstrip("/")
                if not there(got):
                    gone.append(p)
                else:
                    dest.parent.mkdir(parents=True, exist_ok=True)
                    try:
                        os.replace(got, dest)
                    except OSError:
                        rc = subprocess.run((["sudo", "-n"] if (stage / ".root").exists() else []) +
                                            ["bash", "-c", DR_MOVE_BASH, "dr-move", str(dest.parent), dest.name,
                                             os.path.realpath(tree), str(got.parent), got.name,
                                             os.path.realpath(restore)]).returncode
                        if rc:
                            notes.append(f"⚠️ {p}: not moved — " + (
                                "a link on the way leads out of the rehearsal's folder" if rc == 3 else
                                f"the move failed (code {rc}: a folder already there, or sudo needs a password)"))
        if gone:      # (whatever the tool said: it ends well when a name matched nothing)
            notes.append((f"⚠️ {src['label']}: {len(gone)} of {len(incl)} didn't come back from the backup: " + ", ".join(gone[:3]) +
                          (" …" if len(gone) > 3 else "")).encode("utf-8", "replace").decode())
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
            bound = subprocess.run(_dr_sudo() + ["mount", "--bind", dest, str(mp)]).returncode == 0
            ok = bound and subprocess.run(_dr_sudo() + ["mount", "-o", "remount,bind,ro", str(mp)]).returncode == 0
            if bound and not ok:   # (never left WRITABLE: the real copy would be inside the folder deleted at the end)
                subprocess.run(_dr_sudo() + ["umount", str(mp)])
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
                try:
                    dest.parent.mkdir(parents=True, exist_ok=True)
                    shutil.copy2(f, dest)
                except OSError as e:
                    notes.append(f"⚠️ {hf['name']}: {f} couldn't be copied ({e.strerror or e}) - this stack is started without it")
        notes.append(f"⚠️ {hf['name']}: its compose file isn't in your backups — taken from this computer for the "
                     "rehearsal (in a real disaster it would be gone)")
    if full:   # what goes into the VM before the data disk does: the compose files (to know the images)
        def restored(f: str) -> str | None:
            p = tree / f.lstrip("/")
            try:
                if os.stat(p).st_size > 1 << 20:
                    return None
                return p.read_text(errors="replace")
            except (FileNotFoundError, NotADirectoryError, IsADirectoryError):
                return None
            except OSError:      # (root's: it was restored with its own permissions)
                r = subprocess.run(_dr_sudo() + ["head", "-c", "1048577", "--", str(p)], capture_output=True, text=True,
                                   errors="replace") if (stage / ".root").exists() else None
                return r.stdout if r and r.returncode == 0 else None
        mins = [f.lstrip("/") for st in plan.get("stacks") or [] for f, _t in dr_compose_files(st, restored)]
        (work / "min-files.txt").write_text("\n".join(mins) + "\n")
    (stage / "shares.json").write_text(json.dumps(shares, indent=1))
    (folder / "stage-notes.json").write_text(json.dumps(notes))
    for n in notes:
        print(n)
    print(f"\nRestored into {tree}; {len(shares)} folder(s) to share read-only.", flush=True)
    return rc_all


def _mounts_under(folder: Path) -> list[str]:
    """Mount points inside a folder (from /proc/self/mountinfo: the 5th field, spaces written as \\040)."""
    base = os.path.realpath(str(folder)).rstrip("/") + "/"
    out = []
    try:
        for line in open("/proc/self/mountinfo", encoding="utf-8", errors="replace"):
            parts = line.split()
            if len(parts) > 4:
                mp = re.sub(r"\\([0-7]{3})", lambda m: chr(int(m.group(1), 8)), parts[4])
                if mp.startswith(base):
                    out.append(mp)
    except OSError:
        return ["(the list of mounts couldn't be read)"]
    return out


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
            pid = int(pidf.read_text())
            if str(stage).encode() in Path(f"/proc/{pid}/cmdline").read_bytes():      # (only ours: the number may be another program's)
                os.kill(pid, signal.SIGTERM)
    time.sleep(1)
    # (a view that couldn't be closed still shows a real copy inside the folder about to be deleted: nothing is
    # deleted then — said, to be closed by hand)
    left = _mounts_under(stage)
    if left:
        print("Not deleting the rehearsal's files: still mounted inside it — " + ", ".join(left) +
              f". Close them (sudo umount <path>), then end the rehearsal again.")
        return 1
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
    # (what didn't come back counts too: "Everything came back" was said after a restore that failed, or one never done)
    need = {str(it.get("src")) for it in plan["items"] if it["action"] == "scratch"}
    try:
        no_img = any(x.startswith("missing ") for x in (folder / "images.txt").read_text().split("\n"))
    except OSError:
        no_img = False
    ok = ok and need <= set(rep.get("scratch") or {}) and not failed and not no_img \
        and not any(str(n).startswith("⚠️") for n in notes) \
        and not any("couldn't be mounted" in str(n) or "couldn't put" in str(n) for n in rep.get("notes") or []) \
        and bool(stacks or rep.get("shares") or need or any(it["action"] in ("restore", "share") for it in plan["items"]))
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
            fin = sum(1 for c in cs if c.get("done"))
            L.append(f"     containers: {run_n} of {len(cs)} running" + (f", {fin} did its one job and ended" if fin else ""))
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
                         f"{_fmt_dur(r.get('secs') or 0)}" + ("" if r.get("ok") else f" ({r['problem']})" if r.get("problem") else
                                                                     f" (restic exit code {r.get('rc')})"))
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
    dr_note_result(folder, ok)
    return 0 if ok else 1


def dr_note_result(folder: Path, ok: bool) -> None:
    with contextlib.suppress(Exception):
        st = load_state()
        for r in st.get("rehearsals") or []:
            if r.get("dir") == str(folder):
                r.update(last_run=time.time(), last_ok=ok)
        save_state(st)


def run_dr_auto(folder: Path) -> int:
    """The monthly rehearsal: all the way, then removed again; the report goes to 🔔 Notifications."""
    env = {**os.environ, "BM_UNATTENDED": "1"}
    log = folder / "last-run.log.new"
    with open(log, "w") as fh:
        rc = subprocess.run(["bash", str(folder / "rehearse.sh"), "all"], env=env, cwd=folder, stdout=fh, stderr=subprocess.STDOUT).returncode
    with contextlib.suppress(OSError):      # (a rehearsal planned before answers with 1 and these words)
        if "This rehearsal is running already" in log.read_text(errors="replace"):
            rc = 75
    if rc == 75:      # (you're in the middle of one: its VM was ended under you)
        log.unlink(missing_ok=True)
        print("This rehearsal is running already: the monthly one is left out this time.")
        return 0
    os.replace(log, folder / "last-run.log")
    text, ok = dr_report_text(folder)
    down = subprocess.run(["bash", str(folder / "rehearse.sh"), "down"], env=env, cwd=folder, capture_output=True,
                          text=True)
    if down.returncode != 0:   # (restored files or a disk left behind: said in the report, never silent)
        ok = False
        text += "\n\n⚠️ Ending it didn't finish: " + (down.stdout.strip().splitlines() or ["see rehearse.sh down"])[-1]
    dr_note_result(folder, ok)     # (a run that stopped early wrote nothing: the page kept showing last month's ✅)
    state = load_state()
    send_notifications(state, f"🚑 Recovery rehearsal — {socket.gethostname()}" + ("" if ok else " (problems)"),
                       text[:3800], ok=ok, source="Recovery rehearsal")
    return 0 if ok else 1


def run_dr_cleanup(folder: Path) -> int:
    """After the monthly rehearsal's service ended, however it did: a run that was cut off is ended and said."""
    if os.environ.get("SERVICE_RESULT", "success") in ("success", "exit-code"):
        return 0       # (it got to its own end: removed and reported there)
    down = subprocess.run(["bash", str(folder / "rehearse.sh"), "down"], env={**os.environ, "BM_UNATTENDED": "1"}, cwd=folder,
                          capture_output=True, text=True)
    dr_note_result(folder, False)
    send_notifications(load_state(), f"🚑 Recovery rehearsal — {socket.gethostname()} (cut off)",
                       "The monthly recovery rehearsal was stopped before it finished (its 6 hours were up, or this computer was shut "
                       "down), so nothing is proven this month. " + ("What it had made was removed again." if down.returncode == 0 else
                       "⚠️ What it made couldn't all be removed: choose 🧹 End it on the Recovery rehearsal page."),
                       ok=False, source="Recovery rehearsal")
    return 0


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
    py = app_python()
    SYSTEMD_USER_DIR.mkdir(parents=True, exist_ok=True)
    put_file(SYSTEMD_USER_DIR / f"{base}.service",
        f"[Unit]\nDescription=backupmanager: monthly recovery rehearsal {r['name']}\n\n"
        f"[Service]\nType=oneshot\nExecStart={py} {CFGBAK_JOB_BIN} --dr-auto {shlex.quote(r['dir'])}\n"
        # (cut off — its time was up, a shutdown: the VM and the restored files stayed, unsaid)
        f"ExecStopPost={py} {CFGBAK_JOB_BIN} --dr-cleanup {shlex.quote(r['dir'])}\n"
        "TimeoutStartSec=10h\nTimeoutStopSec=15min\n", None)
    put_file(timer, "[Unit]\nDescription=Monthly recovery rehearsal\n\n[Timer]\nOnCalendar=Sun *-*-01..07 03:23\n"
                     "Persistent=true\n\n[Install]\nWantedBy=timers.target\n", None)
    run_systemctl_user("daemon-reload")
    ok, out = run_systemctl_user("enable", "--now", timer.name)
    return ok, ("Every first Sunday of the month at 03:23." if ok else out)


