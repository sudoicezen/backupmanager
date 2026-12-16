# --- snapshot browser backends: restic, borg, kopia, tar ---
def _ctx_env(ctx: dict) -> dict:
    """Environment for a borg / kopia / tar context (secrets via env or a pass command, never argv)."""
    env = dict(os.environ)
    env.update(ctx.get("envd") or {})
    return env


def _tree_from_entries(entries: list[tuple[str, str, int, str]]) -> dict[str, list[dict]]:
    """(absolute path, 'dir'|'file'|'link', size, mtime) → {folder: [child nodes]} (parents filled in)."""
    tree: dict[str, dict[str, dict]] = {}
    for path, typ, size, mtime in entries:
        path = "/" + path.strip("/")
        if path == "/":
            continue
        parent = os.path.dirname(path)
        tree.setdefault(parent, {})[path] = {"name": os.path.basename(path), "type": typ, "path": path,
                                              "size": size, "mtime": mtime}
        # make sure every ancestor folder exists in its parent
        p = parent
        while p != "/":
            pp = os.path.dirname(p)
            tree.setdefault(pp, {}).setdefault(p, {"name": os.path.basename(p), "type": "dir", "path": p,
                                                   "size": 0, "mtime": ""})
            p = pp
    return {k: list(v.values()) for k, v in tree.items()}


def no_snaps_why(ctx: dict) -> str:
    """Why a filtered list can be empty (this job's own backups from this computer only)."""
    f = ctx.get("filter") or []
    tag = f[f.index("--tag") + 1] if "--tag" in f else ""
    host = f[f.index("--host") + 1] if "--host" in f else ""
    if not (tag or host):
        return "none found"
    return (f"no backup of this job from this computer yet ({'tag ' + tag if tag else ''}"
            f"{', ' if tag and host else ''}{'host ' + host if host else ''}) — run the backup once, or check the "
            "computer's name hasn't changed since the last one")


def snap_list(ctx: dict) -> tuple[list[dict] | None, str]:
    """Restore points of a repository, newest first, as dicts with id/short_id/time/hostname/paths/tags/size."""
    kind = ctx.get("kind", "restic")
    if kind == "restic":
        rc, out = _run_quiet(restic_ctx_cmd(ctx, "snapshots", "--json", *ctx.get("filter", [])), timeout=600)
        try:
            snaps = json.loads(out[out.index("["):]) if rc == 0 and "[" in out else None
        except ValueError:
            snaps = None
        if snaps is None:
            return None, out
        for sn in snaps:
            sn["size"] = (sn.get("summary") or {}).get("total_bytes_processed")
        return sorted(snaps, key=lambda x: x.get("time", ""), reverse=True), ""
    if kind == "borg":
        # this job's archives only (<prefix>-<date> — so job "home" never lists "home-docs"): a repository can be
        # shared by several jobs. A repository you imported keeps showing everything (its older archives were named
        # by whatever made them)
        glob = (["--glob-archives", f"{ctx['prefix']}-[0-9][0-9][0-9][0-9]-[0-9][0-9]-[0-9][0-9]T*"]
                if ctx.get("prefix") and not ctx.get("imported") else [])
        res = subprocess.run(["borg", "list", "--json", *glob], capture_output=True, text=True, env=_ctx_env(ctx),
                             timeout=600)
        try:
            arcs = json.loads(res.stdout).get("archives", []) if res.returncode == 0 else None
        except ValueError:
            arcs = None
        if arcs is None:
            return None, res.stderr or res.stdout
        snaps = [{"id": a["name"], "short_id": a["name"][-25:], "time": a.get("time", a.get("start", "")),
                  "hostname": "", "paths": ctx.get("sources", []), "tags": [], "size": None} for a in arcs]
        return sorted(snaps, key=lambda x: x["time"], reverse=True), ""
    if kind == "kopia":
        res = subprocess.run([ctx["script"], "--list"], capture_output=True, text=True,
                             env={**_ctx_env(ctx), "REPO_INDEX": str(ctx.get("repo_index", 1))}, timeout=600)
        out = res.stdout
        try:
            items = json.loads(out[out.index("["):]) if res.returncode == 0 and "[" in out else None
        except ValueError:
            items = None
        if items is None:
            return None, res.stderr or out
        snaps = []
        # (a repository shared by several jobs: this job's folders only — unless none of them is in it: an imported one)
        mine = [it for it in items if (it.get("source") or {}).get("path", "").rstrip("/") in
                {s.rstrip("/") for s in ctx.get("sources") or []}]
        for it in mine or items:
            src = it.get("source") or {}
            root = (it.get("rootEntry") or {})
            snaps.append({"id": it.get("id", ""), "short_id": it.get("id", "")[:10], "time": it.get("startTime", ""),
                          "hostname": src.get("host", ""), "paths": [src.get("path", "/")], "tags": [],
                          "size": ((root.get("summ") or {}).get("size")), "root": root.get("obj", "")})
        return sorted(snaps, key=lambda x: x["time"], reverse=True), ""
    if kind == "tar":
        res = subprocess.run([ctx["script"], "--list"], capture_output=True, text=True,
                             env={**_ctx_env(ctx), "REPO_INDEX": str(ctx.get("repo_index", 1))}, timeout=600)
        if res.returncode != 0:
            return None, res.stderr or res.stdout
        snaps = []
        for name in (l.strip() for l in res.stdout.splitlines()):
            if not re.search(r"\.tar(\.\w+)?(\.gpg)?$", name):
                continue
            m = re.search(r"(\d{4}-\d\d-\d\d)_(\d\d)-(\d\d)-(\d\d)", name)
            t = f"{m.group(1)}T{m.group(2)}:{m.group(3)}:{m.group(4)}" if m else ""
            snaps.append({"id": name, "short_id": name[-30:], "time": t, "hostname": "",
                          "paths": ctx.get("sources", []), "tags": ["gpg"] if name.endswith(".gpg") else [],
                          "size": None})
        return sorted(snaps, key=lambda x: x["time"], reverse=True), ""
    return None, f"unknown kind {kind}"


def _tar_pipeline(ctx: dict, name: str) -> str:
    """Shell pipeline that streams the decrypted, decompressed tar archive to stdout."""
    q = shlex.quote
    dest = ctx["repo"]
    remote = not dest.startswith("/") and ":" in dest
    loc = (dest + name if dest.endswith(":") else dest.rstrip("/") + "/" + name)
    fetch = f"rclone cat {q(loc)}" if remote else f"cat {q(loc)}"
    dec = f" | gpg --batch --yes --pinentry-mode loopback --passphrase-file {q(ctx['pass_file'])} -d" \
        if name.endswith(".gpg") else ""
    base = name[:-4] if name.endswith(".gpg") else name
    unz = {".zst": "zstd -dc", ".gz": "gzip -dc", ".tgz": "gzip -dc", ".xz": "xz -dc", ".bz2": "bzip2 -dc"}
    dz = next((c for e, c in unz.items() if base.endswith(e)), "cat")
    return f"{fetch}{dec} | {dz}"


def kopia_rel(snap: dict, path: str) -> str | None:
    """A path inside a Kopia snapshot, as Kopia wants it (its source's own folder: ""), or None when the path isn't in
    it: a folder ABOVE the source was taken for the source itself — its contents showed one level too high, and a
    restore from there put them over other files."""
    src = (snap.get("paths") or ["/"])[0].rstrip("/") or "/"
    path = path.rstrip("/") or "/"
    if path == src:
        return ""
    if src == "/":
        return path
    return path[len(src):] if path.startswith(src + "/") else None


_SNAP_TREE_CACHE: dict[str, dict] = {}
_TAR_BASES: dict[str, str] = {}   # same keys: where each listed tar archive's paths start


def tar_snap_base(ctx: dict, snap_id: str) -> str:
    """Where a tar archive's paths start: worked out when it was listed (kept as long as its listing is, so a
    browser opened again — a new context — still knows), else the job's current base."""
    key = f"tar|{ctx.get('repo')}|{snap_id}"
    return (ctx.get("tar_bases") or {}).get(snap_id) or _TAR_BASES.get(key) or ctx.get("tar_base", "/")


def snap_ls(ctx: dict, snap: dict, path: str) -> tuple[list[dict], str]:
    """Direct children of path inside a restore point."""
    kind = ctx.get("kind", "restic")
    if kind == "restic":
        rc, out = _run_quiet(restic_ctx_cmd(ctx, "ls", "--json", snap["id"], path), timeout=600)
        nodes = [n for n in restic_json_lines(out) if n.get("struct_type", "node") == "node" and "path" in n]
        return nodes, "" if rc == 0 else out
    if kind == "kopia":
        rel = kopia_rel(snap, path)
        if rel is None:     # (above the source: only the next folder on the way to it)
            src = (snap.get("paths") or ["/"])[0].rstrip("/")
            above = path.rstrip("/") + "/"
            if not src.startswith(above):
                return [], "not in this backup"
            name = src[len(above):].split("/")[0]
            return [{"name": name, "type": "dir", "path": above + name, "size": 0, "mtime": ""}], ""
        res = subprocess.run(["kopia", "ls", "-l", snap["root"] + rel], capture_output=True, text=True,
                             env=_ctx_env(ctx), timeout=600)
        nodes = []
        for line in res.stdout.splitlines():
            m = re.match(r"^(\S+)\s+(\d+)\s+(\d{4}-\d\d-\d\d \d\d:\d\d:\d\d)\s+\S+\s+\S+\s+(.+)$", line)
            if not m:
                continue
            name = m.group(4)
            is_dir = m.group(1).startswith("d") or name.endswith("/")
            name = name.rstrip("/")
            nodes.append({"name": name, "type": "dir" if is_dir else "file",
                          "path": (path.rstrip("/") + "/" + name) if path != "/" else "/" + name,
                          "size": int(m.group(2)), "mtime": m.group(3)})
        return nodes, "" if res.returncode == 0 else (res.stderr or res.stdout)
    key = f"{kind}|{ctx.get('repo')}|{snap['id']}"
    if key not in _SNAP_TREE_CACHE:
        entries: list[tuple[str, str, int, str]] = []
        if kind == "borg":
            res = subprocess.run(["borg", "list", "--json-lines", f"::{snap['id']}"], capture_output=True, text=True,
                                 env=_ctx_env(ctx), timeout=3600)
            if res.returncode != 0:
                return [], res.stderr or res.stdout
            for line in res.stdout.splitlines():
                try:
                    it = json.loads(line)
                except ValueError:
                    continue
                t = it.get("type", "-")
                entries.append(("/" + it.get("path", "").lstrip("/"), "dir" if t == "d" else "link" if t == "l" else "file",
                                int(it.get("size") or 0), str(it.get("mtime", ""))[:16].replace("T", " ")))
        else:  # tar: read the whole archive once (it has no index)
            res = subprocess.run(["sh", "-c", _tar_pipeline(ctx, snap["id"]) + " | tar --quoting-style=escape -tvf -"],
                                 capture_output=True,
                                 text=True, env=_ctx_env(ctx), timeout=7200)
            if res.returncode != 0 and not res.stdout:
                return [], res.stderr
            raw = []
            for line in res.stdout.splitlines():
                m = re.match(r"^(\S)\S*\s+\S+\s+(\d+)\s+(\d{4}-\d\d-\d\d \d\d:\d\d(?::\d\d)?)\s+(.*)$", line)
                if m:
                    nm = m.group(4)      # (only a link's line names where it leads: " -> " may be part of a file's name)
                    nm = nm.split(" -> ")[0] if m.group(1) == "l" else nm.split(" link to ")[0] if m.group(1) == "h" else nm
                    raw.append((tar_unescape(nm), m.group(1), m.group(2),
                                m.group(3)))
            # where this archive's paths start: worked out from the archive itself (the job's folders may have
            # changed since it was made — one folder is stored as <name>/…, several by their full path)
            base = tar_archive_base([r[0] for r in raw], ctx.get("sources") or [], ctx.get("tar_base", "/"))
            ctx.setdefault("tar_bases", {})[snap["id"]] = base
            _TAR_BASES[key] = base
            for name, t, size, when in raw:
                entries.append((os.path.join(base, name.rstrip("/")), "dir" if t == "d" else
                                "link" if t in ("l", "h") else "file", int(size), when))
        _SNAP_TREE_CACHE[key] = _tree_from_entries(entries)
    tree = _SNAP_TREE_CACHE[key]
    if key in _TAR_BASES:
        ctx.setdefault("tar_bases", {})[snap["id"]] = _TAR_BASES[key]
    return tree.get(path.rstrip("/") or "/", []), ""


def tar_unescape(name: str) -> str:
    """A name as tar lists it (its "escape" quoting: \\303\\274 for ü, \\n, \\\\) back to the real name — escaped, a
    drill compared the wrong name and Find a File never matched an accented one."""
    if "\\" not in name:
        return name
    simple = {"n": b"\n", "t": b"\t", "\\": b"\\", "a": b"\a", "b": b"\b", "f": b"\f", "r": b"\r", "v": b"\v",
              "?": b"\x7f"}
    out, i, raw = bytearray(), 0, name.encode("utf-8", "surrogateescape")
    while i < len(raw):
        c = raw[i:i + 1]
        if c == b"\\" and i + 1 < len(raw):
            nxt = raw[i + 1:i + 4]
            if re.fullmatch(rb"[0-7]{3}", nxt):
                out.append(int(nxt, 8))
                i += 4
                continue
            ch = chr(raw[i + 1])
            if ch in simple:
                out += simple[ch]
                i += 2
                continue
        out += c
        i += 1
    return out.decode("utf-8", "surrogateescape")


# --- 🔎 Find a file in any backup ---
def _find_match(pattern: str, icase: bool):
    pat = pattern.strip()
    if not any(ch in pat for ch in "*?["):
        pat = f"*{pat}*"
    if icase:
        pat = pat.lower()
    full = "/" in pat

    def ok(path: str) -> bool:
        s = path if full else os.path.basename(path.rstrip("/"))
        return fnmatch.fnmatchcase(s.lower() if icase else s, pat)
    return ok


def search_backup(ctx: dict, pattern: str, icase: bool = True, max_snaps: int = 10, cancel=None,
                  limit: int = 2000) -> tuple[list[dict], str]:
    """Every version of matching files in one job's backups: [{snap, path, type, size, mtime}], error."""
    kind = ctx.get("kind", "restic")
    snaps, err = snap_list(ctx)
    if snaps is None:
        last = (err.strip().splitlines() or ["couldn't list the backups"])[-1][:200]
        return [], (failure_hint(err) + f" ({last})") if failure_hint(err) else last
    snaps = sorted(snaps, key=lambda x: x.get("time", ""), reverse=True)
    out: list[dict] = []
    if kind == "restic":
        pat = pattern.strip() if any(ch in pattern for ch in "*?[") else f"*{pattern.strip()}*"
        args = ["find", "--json", *ctx.get("filter", [])] + (["--ignore-case"] if icase else []) + ["--", pat]
        rc, txt = _run_quiet(restic_ctx_cmd(ctx, *args), timeout=3600)
        try:
            res = json.loads(txt[txt.index("["):]) if "[" in txt else []
        except ValueError:
            res = []
        by_id = {s["id"]: s for s in snaps}
        for block in res if isinstance(res, list) else []:
            sid = block.get("snapshot", "")
            sn = by_id.get(sid) or next((x for x in snaps if x["id"].startswith(sid)), None)
            if not sn:
                continue
            for m in block.get("matches", []):
                out.append({"snap": sn, "path": m.get("path", ""), "type": m.get("type", "file"),
                            "size": m.get("size") or 0, "mtime": str(m.get("mtime", ""))[:16].replace("T", " ")})
        # (the newest versions first, then the limit: it kept the oldest ones and left the newest out, unsaid)
        out.sort(key=lambda x: x["snap"].get("time", ""), reverse=True)
        if len(out) > limit:
            return out[:limit], ""
        return out, "" if rc == 0 or out else (txt.strip().splitlines() or [""])[-1][:200]
    ok = _find_match(pattern, icase)
    for sn in snaps[:max_snaps]:
        if cancel is not None and cancel.is_set():
            break
        if kind == "kopia":
            src = (sn.get("paths") or ["/"])[0].rstrip("/") or "/"
            try:
                res = subprocess.run(["kopia", "ls", "-l", "-r", sn["root"]], capture_output=True, text=True,
                                     env=_ctx_env(ctx), timeout=1800)
            except (OSError, subprocess.TimeoutExpired) as e:
                return out, str(e)
            for line in res.stdout.splitlines():
                m = re.match(r"^(\S+)\s+(\d+)\s+(\d{4}-\d\d-\d\d \d\d:\d\d:\d\d)\s+\S+\s+\S+\s+(.+)$", line)
                if not m:
                    continue
                rel = m.group(4).rstrip("/")
                path = (src.rstrip("/") + "/" + rel.lstrip("/")) if src != "/" else "/" + rel.lstrip("/")
                if ok(path):
                    out.append({"snap": sn, "path": path, "type": "dir" if m.group(1).startswith("d") else "file",
                                "size": int(m.group(2)), "mtime": m.group(3)[:16]})
        else:   # borg / tar: the whole listing, kept in the browser's cache
            _nodes, e = snap_ls(ctx, sn, "/")
            if e:
                return out, (e.strip().splitlines() or [""])[-1][:200]
            tree = _SNAP_TREE_CACHE.get(f"{kind}|{ctx.get('repo')}|{sn['id']}", {})
            for kids in tree.values():
                for n in kids:
                    if ok(n["path"]):
                        out.append({"snap": sn, "path": n["path"], "type": n["type"], "size": n.get("size") or 0,
                                    "mtime": n.get("mtime", "")})
        if len(out) >= limit:
            break
    return out, ""


def search_fs_snapshots(pattern: str, icase: bool = True, cancel=None, limit: int = 2000,
                        deadline: float = 0) -> list[dict]:
    """ZFS (.zfs/snapshot) and Btrfs read-only snapshots this user can read."""
    ok = _find_match(pattern, icase)
    out: list[dict] = []
    roots: list[tuple[str, str, str, str]] = []   # (snapshot folder, label, time, original folder)
    if shutil.which("zfs"):
        rc, txt = _run_quiet(["zfs", "list", "-H", "-t", "snapshot", "-o", "name,creation", "-p"], timeout=60)
        mps: dict[str, str] = {}
        for line in txt.splitlines() if rc == 0 else []:
            name, _, created = line.partition("\t")
            ds, _, snapname = name.partition("@")
            if ds not in mps:
                r2, mp = _run_quiet(["zfs", "get", "-H", "-o", "value", "mountpoint", ds], timeout=20)
                mps[ds] = mp.strip() if r2 == 0 else ""
            mp = mps[ds]
            if mp.startswith("/") and os.path.isdir(f"{mp}/.zfs/snapshot/{snapname}"):
                when = time.strftime("%Y-%m-%d %H:%M", time.localtime(int(created))) if created.isdecimal() else ""
                roots.append((f"{mp}/.zfs/snapshot/{snapname}", f"ZFS {name}", when, mp))
    for line in Path("/proc/mounts").read_text().splitlines() if os.path.exists("/proc/mounts") else []:
        f = line.split()
        if len(f) > 2 and f[2] == "btrfs":
            for d in ("/.snapshots", "/snapshots", "/@snapshots"):
                base = f[1].rstrip("/") + d
                if os.path.isdir(base):
                    for e in sorted(os.listdir(base), reverse=True)[:30]:
                        p = os.path.join(base, e, "snapshot") if os.path.isdir(os.path.join(base, e, "snapshot")) \
                            else os.path.join(base, e)
                        when = time.strftime("%Y-%m-%d %H:%M", time.localtime(os.stat(p).st_mtime))
                        roots.append((p, f"Btrfs {e}", when, f[1]))
    seen = set()
    for root, label, when, orig in roots:
        if root in seen:
            continue
        seen.add(root)
        for dirpath, dirs, files in os.walk(root, onerror=lambda e: None):
            if (cancel is not None and cancel.is_set()) or (deadline and time.time() > deadline):
                return out
            for nm in dirs + files:
                p = os.path.join(dirpath, nm)
                if ok(p):
                    rel = os.path.relpath(p, root)
                    try:
                        st = os.lstat(p)
                    except OSError:
                        continue
                    out.append({"snap": {"id": root, "short_id": label, "time": when.replace(" ", "T")},
                                "path": os.path.join(orig, rel), "src": p, "type": "dir" if nm in dirs else "file",
                                "size": st.st_size, "mtime": time.strftime("%Y-%m-%d %H:%M",
                                                                           time.localtime(st.st_mtime))})
                    if len(out) >= limit:
                        return out
    return out


# --- 🧹 Exclude advisor: big things in a backup that rarely need backing up ---
EXCLUDE_RULES: list[dict] = [
    # name: folder name matched anywhere; path: ending of the path (…/a/b); safe: ticked by default
    {"name": "node_modules", "why": "JavaScript packages — `npm install` brings them back", "safe": True, "anywhere": True},
    {"name": ".cache", "why": "app caches — rebuilt automatically", "safe": True},
    {"path": ".local/share/Trash", "why": "the desktop's trash", "safe": True},
    {"name": "__pycache__", "why": "compiled Python — rebuilt automatically", "safe": True, "anywhere": True},
    {"name": ".venv", "why": "a Python virtual environment — recreated with pip", "safe": True, "venv": True},
    {"name": "venv", "why": "a Python virtual environment — recreated with pip", "safe": True, "venv": True},
    {"name": "steamapps", "why": "Steam games — Steam downloads them again (saves are usually in the cloud)",
     "safe": False},
    {"path": ".local/share/flatpak", "why": "Flatpak apps — reinstalled from Flathub", "safe": True},
    {"path": ".local/share/containers/storage", "why": "Podman images and layers — pulled again (check for "
                                                       "volumes you need first)", "safe": False},
    {"path": "var/lib/docker/overlay2", "why": "Docker image layers — pulled again (volumes are kept)", "safe": True},
    {"path": "var/lib/docker/image", "why": "Docker image metadata — pulled again", "safe": True},
    {"name": ".npm", "why": "npm's download cache", "safe": True},
    {"path": ".cargo/registry", "why": "Rust's download cache", "safe": True},
    {"path": ".rustup/toolchains", "why": "Rust toolchains — `rustup` installs them again", "safe": True},
    {"path": "go/pkg/mod", "why": "Go's module cache", "safe": True},
    {"path": ".gradle/caches", "why": "Gradle's build cache", "safe": True},
    {"path": ".m2/repository", "why": "Maven's download cache", "safe": True},
    {"name": "GPUCache", "why": "a browser / Electron GPU cache", "safe": True, "anywhere": True},
    {"name": "Code Cache", "why": "a browser / Electron code cache", "safe": True, "anywhere": True},
    {"path": ".local/share/baloo", "why": "KDE's search index — rebuilt automatically", "safe": True},
    {"path": ".local/share/tracker3", "why": "GNOME's search index — rebuilt automatically", "safe": True},
]
EXCLUDE_BIG_EXT = (".iso", ".qcow2", ".vdi", ".vmdk", ".vhd", ".vhdx", ".img")
EXCLUDE_BIG_MIN = 512 * 1024 * 1024


def _dir_size(path: str, deadline: float) -> tuple[int, bool]:
    """Bytes used under path (not crossing into other filesystems); (size, finished in time)."""
    total, done = 0, True
    try:
        dev = os.lstat(path).st_dev
    except OSError:
        return 0, True
    for root, dirs, files in os.walk(path, onerror=lambda e: None):
        if time.time() > deadline:
            return total, False
        keep = []
        for d in dirs:
            try:
                st = os.lstat(os.path.join(root, d))
                if st.st_dev == dev and not os.path.islink(os.path.join(root, d)):
                    keep.append(d)
            except OSError:
                pass
        dirs[:] = keep
        for f in files:
            try:
                total += os.lstat(os.path.join(root, f)).st_blocks * 512
            except OSError:
                pass
    return total, done


def _rule_for(path: str, name: str) -> dict | None:
    for r in EXCLUDE_RULES:
        if "path" in r and (path.endswith("/" + r["path"]) or path == "/" + r["path"]):
            return r
        if r.get("name") == name:
            if r.get("venv") and not os.path.exists(os.path.join(path, "pyvenv.cfg")):
                continue
            return r
    return None


def tar_archive_base(names: list[str], sources: list[str], default: str = "/") -> str:
    """The folder a tar archive's paths are relative to. Stored by full path (several folders: home/alex/Photos/…)
    → "/"; one folder stored as <name>/… → the folder that holds it."""
    # (a leading "./" or "/" goes — never the dot of a hidden folder: .config/x is in ".config", not "config")
    tops = {t for t in (re.sub(r"^(?:\./|/)+", "", n).split("/")[0] for n in names) if t not in ("", ".")}
    if not tops:
        return default
    full = {s.strip("/").split("/")[0] for s in sources if s.strip("/")}
    if any("/" in s.strip("/") for s in sources) and tops <= full:
        return "/"
    for s in sources:   # one folder: its name is the only top-level entry
        s = s.rstrip("/")
        if tops == {os.path.basename(s)}:
            return os.path.dirname(s) or "/"
    return default


def exclude_pattern(kind: str, path: str, source: str, name_wide: str = "", tar_base: str = "/") -> str:
    """The exclude for one folder (or, with name_wide, every folder of that name) in each tool's own syntax."""
    if name_wide:
        return {"borg": f"*/{name_wide}", "kopia": f"{name_wide}/"}.get(kind, name_wide)
    if kind == "kopia":
        # (the full path: the script turns it into a rule for the ONE folder that holds it — a "/build" rule went to
        # every folder of the job, and left out ~/Documents/build too)
        return path if os.path.relpath(path, source) != "." else "/"
    if kind == "tar":
        return os.path.relpath(path, tar_base)
    return path


def exclude_advice(kind: str, job: dict, state: dict, budget: float = 60.0, cancel=None) -> dict:
    """Scan a job's folders for things worth excluding. {'items': [...], 'overlaps': [...], 'partial': bool}."""
    sources = [os.path.realpath(os.path.expanduser(s)) for s in
               (job.get("paths") or [] if kind == "backrest" else job_sources(job))]
    tar_base = os.path.dirname(sources[0]) if len(sources) == 1 else "/"
    current = excl_list(job.get("excludes") or [])
    have = set(current)
    deadline = time.time() + budget
    items: dict[str, dict] = {}
    name_hits: dict[str, list] = {}
    partial = False
    # backups kept inside what this job backs up (the backup would back itself up)
    for k2, j2 in [("restic", j) for j in state.get("restic_jobs", [])] + \
            [(j.get("engine", "borg"), j) for j in state.get("backup_jobs", [])]:
        for r in restic_repos(j2):
            rp = os.path.realpath(os.path.expanduser(r["repo"])) if r["repo"].startswith(("/", "~")) else ""
            for src in sources:
                if rp and (rp == src or rp.startswith(src.rstrip("/") + "/")) and rp != src:
                    items[rp] = {"path": rp, "size": 0, "done": True, "safe": True, "source": src,
                                 "why": f"holds the backups of {k2} job '{j2['name']}' — a backup of backups "
                                        "only wastes space", "name": ""}
    for src in sources:
        if not os.path.isdir(src):
            continue
        try:
            dev = os.lstat(src).st_dev
        except OSError:
            continue
        for root, dirs, files in os.walk(src, onerror=lambda e: None):
            if (cancel and cancel.is_set()) or time.time() > deadline:
                partial = True
                break
            keep = []
            for d in dirs:
                p = os.path.join(root, d)
                try:
                    st = os.lstat(p)
                except OSError:
                    continue
                if st.st_dev != dev or os.path.islink(p):
                    continue
                r = _rule_for(p, d)
                if r:
                    size, done = _dir_size(p, min(deadline, time.time() + 20))
                    if r.get("anywhere"):
                        name_hits.setdefault(r["name"], []).append((p, size, src))
                    elif size >= 1024 * 1024:
                        items[p] = {"path": p, "size": size, "done": done, "safe": r["safe"], "why": r["why"],
                                    "source": src, "name": ""}
                    continue    # don't look inside what's suggested
                if p in items:
                    continue
                keep.append(d)
            dirs[:] = keep
            for f in files:
                if f.lower().endswith(EXCLUDE_BIG_EXT):
                    p = os.path.join(root, f)
                    try:
                        size = os.lstat(p).st_blocks * 512
                    except OSError:
                        continue
                    if size >= EXCLUDE_BIG_MIN:
                        items[p] = {"path": p, "size": size, "done": True, "safe": False, "source": src, "name": "",
                                    "why": "a disk / ISO image — huge, and any change re-uploads a lot; back it "
                                           "up separately if you need it"}
    for name, hits in name_hits.items():
        size = sum(h[1] for h in hits)
        if size < 1024 * 1024:
            continue
        r = next(x for x in EXCLUDE_RULES if x.get("name") == name)
        items[f"*{name}"] = {"path": f"every '{name}' folder ({len(hits)} found)", "size": size, "done": True,
                             "safe": r["safe"], "why": r["why"], "source": hits[0][2], "name": name}
    out = []
    for it in sorted(items.values(), key=lambda x: -x["size"]):
        it["pattern"] = exclude_pattern(kind, it["path"], it["source"], it["name"], tar_base)
        if it["pattern"] in have:
            continue
        out.append(it)
    return {"items": out, "overlaps": job_overlaps(kind, job, state), "partial": partial}


def _dest_key(d: str) -> str:
    """Where a backup goes, roughly: the remote's name, or the local folder."""
    if re.match(r"^[A-Za-z0-9_.-]+:", d) and not d.startswith(("/", "~")):
        return d.split(":", 1)[0] + ":" + d.split(":", 1)[1].strip("/").split("/")[0]
    return os.path.realpath(os.path.expanduser(d))


def repo_key(d: str) -> str:
    """The exact repository a destination names (login left out, trailing / ignored, local paths resolved) —
    unlike _dest_key, two repositories in one bucket / on one server stay apart."""
    d = (d or "").strip()
    if d.lower().startswith("local:"):          # (restic's "local:/x" is the folder /x)
        d = d[6:]
    if d.startswith(("/", "~")):
        return os.path.realpath(os.path.expanduser(d)).rstrip("/") or "/"
    d = re.sub(r"^((?:[a-z0-9+]+:)?[a-z0-9+]+://)[^/@\s]+@", r"\1", d, flags=re.I)
    d = re.sub(r"^(sftp:)[^/@:\s]+@", r"\1", d, flags=re.I)              # (sftp:user@host:/x — the login left out)
    d = re.sub(r"^(s3:)https?://", r"\1", d, flags=re.I)                   # (s3:https://host/b is s3:host/b)
    return d.rstrip("/")


def job_overlaps(kind: str, job: dict, state: dict) -> list[str]:
    """Other jobs that already copy (part of) the same folders to the same place."""
    mine_src = [os.path.realpath(os.path.expanduser(s)) for s in
                (job.get("paths") or [] if kind == "backrest" else job_sources(job))]
    mine_dst = {_dest_key(r["repo"]) for r in restic_repos(job)} if kind != "backrest" else \
        {_dest_key(job.get("uri") or "")}
    others = [("restic", j, [r["repo"] for r in restic_repos(j)], job_sources(j)) for j in state.get("restic_jobs", [])] + \
        [(j.get("engine", "borg"), j, [r["repo"] for r in restic_repos(j)], job_sources(j))
         for j in state.get("backup_jobs", [])] + \
        [("sync", j, sync_dests(j), [j["source"]]) for j in state.get("syncs", []) if j.get("source")]
    out = []
    for k2, j2, dests, srcs in others:
        if j2 is job:
            continue
        both = [d for d in dests if _dest_key(d) in mine_dst]
        if not both:
            continue
        for s2 in srcs:
            s2 = os.path.realpath(os.path.expanduser(s2))
            for s in mine_src:
                if s == s2 or s.startswith(s2.rstrip("/") + "/") or s2.startswith(s.rstrip("/") + "/"):
                    out.append(f"{k2} job '{j2.get('name') or j2.get('label') or j2.get('id')}' also copies {s2} "
                               f"to {both[0]}")
                    break
            else:
                continue
            break
    return out


