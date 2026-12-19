"""backupmanager plugin: Immich (photos) — back it up the way Immich's own docs say, and how to put it back.

This is the reference plugin (see PLUGINS.md): it uses only `bm` (the app's building blocks) and the plugin contract —
PLUGIN, actions(app), page(app), contributes(app, where), doctor_rows(state). Immich's docs (docs.immich.app › Administration › Backup and Restore):
back up the database AND the files together — Immich keeps the file paths in its database and doesn't rescan the
library; the files that matter are UPLOAD_LOCATION's library/, upload/ and profile/ (thumbs/ and encoded-video/ are
made again from them); a database dump must be restored into the same Immich version it came from.
"""

PLUGIN = {
    "id": "immich",
    "title": "Immich (photos)",
    "version": "6",
    "api": 1,
    "about": "Finds your running Immich, backs up its database (a dump before every backup) together with the "
             "photo folders that matter, its .env and compose file, and the Immich version — and explains how to "
             "put it back.",
}

IMAGE_SERVER = "immich-app/immich-server"


_CACHE: dict = {}


def _containers(bm) -> list[dict]:
    """Running containers with their image and compose labels — docker AND podman (`inspect`: labels as JSON, not
    the comma-joined text `ps` gives). Cached for a minute (the Setup Doctor asks often). What couldn't be asked is kept
    for couldnt_ask(): "no answer" was said as "Immich isn't running"."""
    import json
    import time
    if _CACHE.get("t", 0) > time.time() - 60:
        return _CACHE["rows"]
    rows, silent = [], []
    for cli in ("docker", "podman"):
        if not bm.shutil.which(cli):
            continue
        rc, ids = bm._run_quiet([cli, "ps", "-q"], timeout=10)
        if rc != 0:
            silent.append(f"{cli}: {(ids.strip().splitlines() or ['no answer'])[-1].strip()[:160]}")
            continue
        if not ids.split():
            continue
        _rc, out = bm._run_quiet([cli, "inspect", *ids.split()], timeout=15)
        try:
            # (one that stopped between the two: its error comes along, the others' details are there all the same)
            data = json.JSONDecoder().raw_decode(out, out.index("["))[0]
        except ValueError:
            data = []
        if not data:
            silent.append(f"{cli} inspect: no answer")
        for c in data:
            cfg = c.get("Config") or {}
            rows.append({"cli": cli, "name": (c.get("Name") or "").lstrip("/"), "image": cfg.get("Image") or "",
                         "labels": cfg.get("Labels") or {}, "mounts": c.get("Mounts") or []})
    # (no answer, or nothing running, is remembered for a few seconds only: long enough that the Doctor doesn't wait for a hanging docker at each of
    # its questions)
    _CACHE.update(t=time.time() - (50 if silent or not rows else 0), rows=rows, silent=silent)
    return rows


def couldnt_ask() -> str:
    """Why the last look for Immich can't say "it isn't running" ('' = everything answered)."""
    return "; ".join(_CACHE.get("silent") or [])


def _not_found(default: str) -> str:
    why = couldnt_ask()
    return default if not why else ("Couldn't ask which containers run here, so it isn't known whether Immich does. Can you run docker / "
                                    f"podman as yourself (the docker group), and is it running?\n\n{why}")


def _env(path) -> dict:
    out = {}
    try:
        for line in open(path, encoding="utf-8", errors="replace"):
            line = line.strip()
            if line and not line.startswith("#") and "=" in line:
                k, v = line.split("=", 1)
                v = v.split(" #", 1)[0].strip()          # (a comment after the value)
                out[k.strip()] = v.strip('"').strip("'")
    except OSError:
        pass
    return out


def find_immich(bm) -> dict | None:
    """The running Immich: its server and database containers, its compose folder, and where it keeps things."""
    import os
    cs = _containers(bm)
    svc = lambda c: c["labels"].get("com.docker.compose.service", "")  # noqa: E731
    srv = next((c for c in cs if IMAGE_SERVER in c["image"] or svc(c) == "immich-server"), None)
    if not srv:
        return None
    proj = srv["labels"].get("com.docker.compose.project", "")
    wd = srv["labels"].get("com.docker.compose.project.working_dir", "")
    same = [c for c in cs if c["cli"] == srv["cli"] and proj and c["labels"].get("com.docker.compose.project") == proj]
    db = next((c for c in same if svc(c) == "database"), None) or \
        next((c for c in same if "postgres" in c["image"] or "postgres" in c["name"]), None)
    env = _env(os.path.join(wd, ".env")) if wd else {}
    up = env.get("UPLOAD_LOCATION", "")
    if up and not up.startswith("/") and wd:
        up = os.path.normpath(os.path.join(wd, up))
    files = [f for f in srv["labels"].get("com.docker.compose.project.config_files", "").split(",") if f]
    return {"cli": srv["cli"], "server": srv["name"], "image": srv["image"], "db": db["name"] if db else "",
            "dir": wd, "upload": up, "db_user": env.get("DB_USERNAME", "postgres"),
            "db_name": env.get("DB_DATABASE_NAME", "immich"), "db_data": env.get("DB_DATA_LOCATION", ""),
            "files": files, "external": _external(srv, up, wd), "remade": _remade(srv)}


# Where Immich's server keeps its own things, in its container (the old name and the new one)
OWN_PLACES = ("/data", "/usr/src/app/upload")


def _remade(srv: dict) -> list:
    """What Immich makes again from the photos (thumbs, encoded-video), where it's mounted from a place of its own (Immich's
    "custom locations": often a fast disk). Never backed up, and nothing is missing without it."""
    mine = {f"{o}/{d}" for o in OWN_PLACES for d in ("thumbs", "encoded-video")}
    return sorted({str(m.get("Source") or "").rstrip("/") for m in srv.get("mounts") or []
                   if str(m.get("Destination") or "").rstrip("/") in mine} - {""})


def _external(srv: dict, up: str, wd: str) -> list:
    """Folders with photos mounted into Immich's server from outside its own photo folder: external libraries, and its
    library / upload / profile / backups when they're kept elsewhere. They weren't in the backup, and nothing said so
    (docs.immich.app › Features › Libraries)."""
    import os
    out, remade = [], _remade(srv)
    for m in srv.get("mounts") or []:
        src, dst = str(m.get("Source") or ""), str(m.get("Destination") or "").rstrip("/")
        if m.get("Type") != "bind" or not os.path.isdir(src) or dst in OWN_PLACES or src.rstrip("/") in remade or \
                src.startswith(("/etc", "/dev", "/proc", "/sys", "/run", "/var/run")):
            continue
        inside = lambda d: bool(d) and (src + "/").startswith(d.rstrip("/") + "/")  # noqa: E731
        if not inside(up) and not inside(wd):
            out.append(src)
    out = sorted(set(out))
    return [x for x in out if not any(x != y and (x + "/").startswith(y.rstrip("/") + "/") for y in out)]


def backup_preset(bm, im: dict) -> dict:
    """What the first-backup guide makes for Immich: the folders that matter, and the steps before each backup."""
    import os
    dumps = os.path.join(str(bm.Path.home()), "immich-db-dumps")
    up, wd = (im.get("upload") or "").rstrip("/"), (im.get("dir") or "").rstrip("/")
    under = lambda p, d: bool(d) and (p == d or p.startswith(d + "/"))  # noqa: E731
    keep = [os.path.join(up, d) for d in ("library", "upload", "profile", "backups")
            if up and os.path.isdir(os.path.join(up, d))] or ([up] if up else [])
    # (backup scripts take folders: the compose folder holds docker-compose.yml and .env — and often the photos too)
    folders = ([wd] if wd and os.path.isdir(wd) else []) + [k for k in keep if not under(k, wd)]
    ext = [x for x in im.get("external") or [] if not any(under(x, f) for f in folders)]
    folders += ext
    if any(under(dumps, f) for f in folders):    # (Immich's folder is your home: the dumps are in it already)
        dumps_src: list = []
    else:
        dumps_src = [dumps]
    # never the live database files (the dump is what restores; they're unreadable to you anyway) nor what Immich
    # makes again from the photos
    skip = [p for p in ([im.get("db_data")] + [os.path.join(up, d) for d in ("thumbs", "encoded-video")] if up else
                        [im.get("db_data")]) if p]
    skip = [p if p.startswith("/") else os.path.normpath(os.path.join(wd, p)) for p in skip]
    # (kept in a place of their own, inside a folder that's backed up)
    skip += [p for p in im.get("remade") or [] if p not in skip and any(under(p, f) and p != f for f in folders)]
    q = bm.shlex.quote
    vf = q(os.path.join(dumps, "immich-version.txt"))
    return {
        "title": "Immich",
        "name": "immich",
        "sources": folders + dumps_src,
        # (no dump, no backup: photos saved without their database can't be put back — Immich's docs)
        "pre_strict": True,
        "excludes": skip,
        "note": "Immich: its database (dumped before every backup), the photo folders that matter, its folder (with "
                "its .env and compose file), and which Immich version made them."
                + ("\n\n📁 Also the photo folders Immich has outside its own: " + ", ".join(ext) + ". Backed up elsewhere already? Take them out of the "
                   "list of folders." if ext else ""),
        "pre_steps": [
            {"type": "postgres", "container": im["db"], "folder": dumps, "user": im["db_user"], "keep": 7,
             "cli": im["cli"],
             "label": "Immich's database (a full dump of its database server)"},
            {"type": "command", "label": "which Immich version made this backup",
             # (the image as named, its exact ID, and the version Immich's image says it is — a tag like "release"
             # alone doesn't say which version; written to a .part first: a failed look never blanks the old one)
             "command": f"{im['cli']} inspect --format '{{{{.Config.Image}}}} {{{{.Image}}}}' {q(im['server'])} > {vf}.part"
                        f" && {im['cli']} image inspect --format "
                        f"'{{{{index .Config.Labels \"org.opencontainers.image.version\"}}}}' "
                        f"\"$({im['cli']} inspect --format '{{{{.Image}}}}' {q(im['server'])})\" >> {vf}.part"
                        f" && mv -f {vf}.part {vf}"},
        ],
    }


def restore_text(im: dict | None) -> str:
    """How to put Immich back — with the names found here (Immich's docs: docs.immich.app › Administration › Backup
    and Restore; its steps change between versions — its version picker has yours)."""
    im = im or {}
    pg, user, cli = im.get("db") or "immich_postgres", im.get("db_user") or "postgres", im.get("cli") or "docker"
    data = im.get("db_data") or "DB_DATA_LOCATION (in .env)"
    return f"""Putting Immich back

1. Restore the files from your backup (♻️ Restore on the job): the photo folders (library, upload, profile,
   backups) to where UPLOAD_LOCATION points, .env and the compose file to Immich's folder, and ~/immich-db-dumps.
2. Use the same Immich version the backup was made with, or one Immich says is compatible — it's in
   ~/immich-db-dumps/immich-version.txt (the image, its exact ID, and its version). Set IMMICH_VERSION in .env.
3. Put the database back — the newest {pg}-<date>.sql.gz in ~/immich-db-dumps (a full dump of the database server,
   made before every backup):
   • Start from an EMPTY database: stop Immich (`{cli} compose down`), then move the database folder
     ({data}) aside — `down -v` doesn't remove a database kept in a folder.
   • Then, in Immich's folder:
       {cli} compose create && {cli} start {pg} && sleep 10
       gunzip --stdout <the .sql.gz> | sed "s/SELECT pg_catalog.set_config('search_path', '', false);/SELECT pg_catalog.set_config('search_path', 'public, pg_catalog', true);/g" \\
         | {cli} exec -i {pg} psql --dbname=postgres --username={user}
     (a few "role … already exists" / "current user cannot be dropped" lines are normal for this kind of dump)
       {cli} compose up -d
   • Immich 2.5 and newer can also restore its OWN dumps (UPLOAD_LOCATION/backups — they're in this backup too)
     from its web page: Administration › Maintenance (it makes a restore point first).
4. Open Immich and check a few albums and photos before deleting anything else.

Immich changes between versions: if these steps don't match yours, follow the Backup and Restore page of
docs.immich.app for your version (its version picker)."""


def _protect(app):
    """Look for Immich off the screen's thread (docker can take a while), then hand the guide its preset."""
    app.set_status("📸 Looking for Immich…")

    def look():
        im = find_immich(BM)
        app.call_from_thread(_protect_found, app, im)
    app.run_worker(look, thread=True, exclusive=True, group="plugin-immich")


def _protect_found(app, im):
    if not im:
        app._result("📸 Immich", False, _not_found("No running Immich found (a container from immich-app/immich-server). Start "
                    "it, and make sure you can run docker / podman as yourself (the docker group), then try again."))
        return
    if not im["upload"] or not BM.os.path.isdir(im["upload"]):
        app._result("📸 Immich", False, f"Found Immich ({im['server']}) but not its photo folder: UPLOAD_LOCATION in "
                    f"{im['dir'] or 'its folder'}/.env is {im['upload'] or 'missing'}.")
        return
    if not im["db"]:
        app._result("📸 Immich", False, f"Found Immich ({im['server']}) but not its database container — a backup "
                    "without the database can't be restored (Immich keeps the photos' paths in it).")
        return
    app._firstrun_guide(preset=backup_preset(BM, im))


# ---------------- 🚀 set up a new Immich (through the Docker plugin) ----------------
# Immich's own install (docs.immich.app › Install › Docker Compose): its docker-compose.yml and example.env FROM THE
# RELEASE (the file on main may not match a release), .env with UPLOAD_LOCATION, DB_DATA_LOCATION (a local disk — not a
# network share) and DB_PASSWORD (letters and digits only), then `docker compose up -d`; the web page is on port 2283.
RELEASES = "https://api.github.com/repos/immich-app/immich/releases/latest"
RELEASE_FILE = "https://github.com/immich-app/immich/releases/download/{tag}/{name}"


HWACCEL = ("hwaccel.transcoding.yml", "hwaccel.ml.yml")   # (the compose file names them when you turn them on)


def latest_release(bm) -> tuple[str, str, str, dict]:
    """(tag, docker-compose.yml, example.env, {hardware-acceleration file: text}) of Immich's latest release."""
    import json
    tag = json.loads(bm._http_get(RELEASES, timeout=20).decode())["tag_name"]
    get = lambda n: bm._http_get(RELEASE_FILE.format(tag=tag, name=n), timeout=30).decode()  # noqa: E731
    extra = {}
    for n in HWACCEL:
        try:
            extra[n] = get(n)
        except Exception:  # noqa: BLE001 — optional: only needed if you turn acceleration on later
            pass
    return tag, get("docker-compose.yml"), get("example.env"), extra


def local_only(compose: str) -> str:
    """Immich's web port for this computer only (127.0.0.1) — Docker publishes ports past the firewall, so this is
    the way to keep it off the network."""
    import re
    return re.sub(r"(['\"]?)(?<![\d.:])2283:2283\1", r"\g<1>127.0.0.1:2283:2283\1", compose)


def make_env(example: str, tag: str, upload: str, db_data: str, tz: str) -> str:
    """Immich's example.env with your folders, a random database password (letters and digits, as Immich asks), your
    time zone, and the exact version pinned (updates happen when you choose; a backup always knows its version)."""
    import re
    import secrets
    import string
    pw = "".join(secrets.choice(string.ascii_letters + string.digits) for _ in range(32))
    vals = {"UPLOAD_LOCATION": upload, "DB_DATA_LOCATION": db_data, "DB_PASSWORD": pw, "IMMICH_VERSION": tag,
            "TZ": tz}
    out, seen = [], set()
    for line in example.splitlines():
        m = re.match(r"^\s*#?\s*([A-Z_]+)=", line)
        if m and m.group(1) in vals and m.group(1) not in seen:
            seen.add(m.group(1))
            out.append(f"{m.group(1)}={vals[m.group(1)]}")
        else:
            out.append(line)
    out += [f"{k}={v}" for k, v in vals.items() if k not in seen]
    return "\n".join(out) + "\n"


def _network_fs(bm, path: str) -> str:
    """The file system type of the folder (or its nearest existing parent) when it's a network share, else ''."""
    import os
    p = os.path.abspath(path)
    while p != "/" and not os.path.exists(p):
        p = os.path.dirname(p)
    rc, out = bm._run_quiet(["findmnt", "-n", "-o", "FSTYPE", "--target", p], timeout=10)
    t = out.strip().lower() if rc == 0 else ""
    return t if t.startswith(("nfs", "cifs", "smb", "fuse.sshfs", "fuse.rclone", "9p", "ceph", "glusterfs", "davfs",
                              "fuse.davfs", "fuse.s3fs", "fuse.glusterfs")) else ""


def _deploy(app):
    import os
    bm = BM
    cc = (getattr(app, "loaded_modules", {}) or {}).get("container_common")
    if not bm.shutil.which("docker") or "docker" not in (app.state.get("plugins_enabled") or []) or not cc:
        app._result("🚀 Set up Immich", False, "This uses the Docker plugin: turn it on in 🧩 Plugins (click Docker › "
                    "Install / Turn it on), open its page once, then come back here.")
        return
    if not bm.dep_installed("docker-compose"):   # (Immich is a compose stack: offered for install, then come back)
        app.check_utility_dependencies(force_prompt=True, dep_ids_override=["docker-compose"],
                                       label_override="setting up Immich (it's a compose stack)")
        return
    # (looked for off the screen's thread: docker can take a while to answer — the app froze meanwhile)
    app.set_status("📸 Looking for Immich…")

    def look():
        try:
            im = find_immich(BM)
        except Exception:  # noqa: BLE001 — (never left on "Looking for Immich…")
            im = None
        app.call_from_thread(_deploy_form, app, cc, im)
    BM.threading.Thread(target=look, daemon=True).start()


def _deploy_form(app, cc, im):
    import os
    bm = BM
    if im:
        app._result("🚀 Set up Immich", False, "Immich already runs here — use 📸 Protect my Immich to back it up.")
        return
    home = str(bm.Path.home())
    try:
        tz = os.path.realpath("/etc/localtime").split("zoneinfo/", 1)[1]
    except (IndexError, OSError):
        tz = "UTC"
    fields = [
        {"kind": "note", "value": "Immich's own setup (its compose file and settings from its latest release), made "
                                  "through the Docker plugin. Nothing is downloaded or started until you press "
                                  "Set it up."},
        {"kind": "input", "browse": "folder", "id": "dir", "label": "Immich's folder (its compose file and .env):",
         "value": os.path.join(home, "immich-app")},
        {"kind": "input", "browse": "folder", "id": "upload", "label": "Where your photos and videos go:",
         "value": os.path.join(home, "immich-app", "library")},
        {"kind": "input", "browse": "folder", "id": "db", "label": "Where its database goes (a LOCAL disk — not a "
                                                                   "network share):",
         "value": os.path.join(home, "immich-app", "postgres")},
        {"kind": "input", "id": "tz", "label": "Time zone:", "value": tz},
        {"kind": "select", "id": "reach", "label": "Who can open Immich's web page (port 2283)?", "value": "network",
         "options": [("Phones and computers on my network (Immich's default)", "network"),
                     ("Only this computer (reach it from elsewhere through SSH or WireGuard)", "local")]},
        {"kind": "note", "value": "[dim]Docker opens its port itself, past this computer's firewall: \"only this "
                                  "computer\" binds it to 127.0.0.1 in the compose file — that's what keeps it off "
                                  "the network.[/dim]"},
    ]

    def validate(v):
        for k in ("dir", "upload", "db"):
            pth = os.path.expanduser(v[k].strip())
            if not pth.startswith("/"):
                return "Use full paths (or 📂 Browse)."
            if any(c in pth for c in "$#\"'"):
                return "Paths for Immich can't have $ # or quotes in them."
        for k, what in (("dir", "Immich"), ("db", "its database")):
            d = os.path.expanduser(v[k].strip())
            if os.path.isdir(d) and os.listdir(d):
                return f"{d} isn't empty — choose a new folder for {what}."
        known = getattr(getattr(cc, "_pages", {}).get("view-docker"), "_known", lambda: {})()
        if "immich" in (known or {}):
            return "A Docker stack called immich is known already (maybe stopped) — Docker page: start or remove it."
        net = _network_fs(bm, os.path.expanduser(v["db"].strip()))
        if net:
            return f"The database folder is on a network share ({net}) — Immich doesn't support that: use a local disk."
        return None

    def go(v):
        if not v:
            return
        app.set_status("🚀 Fetching Immich's latest release (its compose file and settings)…")
        app.run_worker(lambda: _fetch_then_create(app, cc, v), thread=True, exclusive=True, group="plugin-immich")
    app.push_screen(bm.FormModal("🚀 Set up Immich", fields, "Set it up", "success", validate), go)


def _fetch_then_create(app, cc, v):
    import os
    try:
        tag, compose, example, extra = latest_release(BM)
    except Exception as e:  # noqa: BLE001
        app.call_from_thread(app._result, "🚀 Set up Immich", False, f"Couldn't fetch Immich's release files: {e}")
        return
    if v.get("reach") == "local":
        before = compose
        compose = local_only(compose)
        if compose == before or "127.0.0.1:2283:2283" not in compose:
            # (Immich's compose file says its port some other way now: starting it would open it to the network,
            # past the firewall — the opposite of what you chose)
            app.call_from_thread(app._result, "🚀 Set up Immich", False, "Couldn't keep Immich to this computer: its "
                                 "compose file doesn't give the port the way it used to. Nothing was written — choose "
                                 "\"Phones and computers on my network\", or bind the port by hand after.")
            return
    # (the Docker page finds docker / its compose — and asks for sudo if docker needs it — before anything is written:
    # a page not opened yet this session hasn't looked)
    page = getattr(cc, "_pages", {}).get("view-docker")
    # (looked at again when compose wasn't found — it may have been installed a moment ago)
    if page is not None and (not getattr(page, "ready", True) or getattr(page.eng, "compose", "x") is None):
        try:
            page.ready = page.eng.detect(app)
        except Exception:  # noqa: BLE001
            page.ready = False
    comp = getattr(getattr(page, "eng", None), "compose", "x")
    if page is not None and (not page.ready or comp is None):
        app.call_from_thread(app._result, "🚀 Set up Immich", False, "Docker isn't usable here yet (not installed, not "
                             "running, or Docker Compose missing) — open the Docker page: it says what's needed. "
                             "Nothing was written.")
        return
    if isinstance(comp, list) and comp and comp[-1].endswith("-compose"):
        # (the separate docker-compose program: v1 can't run Immich's compose file — Immich needs compose v2)
        rc, out = BM._run_quiet(comp + ["version", "--short"], timeout=20)
        if rc == 0 and out.strip().lstrip("v").startswith("1."):
            app.call_from_thread(app._result, "🚀 Set up Immich", False, f"This computer's docker-compose is version "
                                 f"{out.strip()} — Immich needs Docker Compose version 2. Install docker-compose-plugin "
                                 "from Docker's own repository (docs.docker.com → Install). Nothing was written.")
            return
    env = make_env(example, tag, os.path.expanduser(v["upload"].strip()), os.path.expanduser(v["db"].strip()),
                   v["tz"].strip() or "UTC")
    app.call_from_thread(_create, app, cc, v, tag, compose, env, extra)


def _create(app, cc, v, tag, compose, env, extra=None):
    import os
    folder = os.path.expanduser(v["dir"].strip())
    for k in ("upload", "db"):
        try:
            os.makedirs(os.path.expanduser(v[k].strip()), exist_ok=True)
        except OSError as e:
            app._result("🚀 Set up Immich", False, f"Couldn't make {v[k]}: {e.strerror}")
            return
    page = getattr(cc, "_pages", {}).get("view-docker")
    if page is None:
        app._switch_to_view("view-docker")
        page = getattr(cc, "_pages", {}).get("view-docker")
    if page is None:
        app._result("🚀 Set up Immich", False, "Open the Docker page once, then try again.")
        return
    BM.log_activity("Immich", f"setting up Immich {tag} in {folder} (photos in {v['upload']})")
    if not page._create_stack("immich", folder, compose, env, True):      # (said there why: "is starting" was shown all the same)
        return
    # (writes them, .env readable by you only; ▶ up)
    for name, text in (extra or {}).items():   # (hardware acceleration: there when you turn it on, as Immich says)
        try:
            with open(os.path.join(folder, name), "w", encoding="utf-8") as fh:
                fh.write(text)
        except OSError:
            pass
    app._menu_fns(f"🚀 Immich {tag} is starting (the first start downloads it — a few minutes)", [
        ("📸 Protect it now — its database and photos, backed up together (when it's up)", lambda: _protect(app)),
        ("🌐 Where to open it: http://" + ("127.0.0.1" if v.get("reach") == "local" else "<this computer>") +
         ":2283 — the first visit makes the admin account", lambda: None),
        ("Later (🧩 Plugins › Immich › 📸 Protect my Immich)", lambda: None)])


def actions(app) -> list:
    return [("📸 Protect my Immich — its database and photos, backed up together", lambda: _protect(app)),
            ("🔧 Repair my Immich backup (one made before 2026.12.10.184 can't work)", lambda: _repair(app)),
            ("🚀 Set up a new Immich here (through the Docker plugin)", lambda: _deploy(app)),
            ("♻️ How to put Immich back from a backup", lambda: _restore_help(app)),
            ("❓ What gets backed up, and why", lambda: app._show_text("📸 Immich", __doc__))]


def _protecting_jobs(state: dict, im: dict) -> list:
    """The backup jobs that dump this Immich's database first."""
    jobs = state.get("restic_jobs", []) + state.get("backup_jobs", []) + state.get("backrest_jobs", [])

    def dumps(st: dict) -> bool:   # (only a step that dumps the database: "which Immich version made this backup" alone isn't one)
        named = im.get("db") and im["db"] in str(st.get("container", "")) or "immich" in str(st.get("label", "")).lower()
        if st.get("type") == "postgres":
            return bool(named)
        cmd = str(st.get("command", ""))
        return st.get("type") == "command" and "pg_dump" in cmd and bool(named or im.get("db") and im["db"] in cmd)
    return [j for j in jobs if any(dumps(st) for st in j.get("pre_steps") or [])]


def _broken_jobs(state: dict, im: dict) -> list:
    """Jobs made by 📸 Protect my Immich before 2026.12.10.184: single files among their sources (the scripts take
    folders), so every run stopped at "does not exist" — nothing was ever backed up."""
    import os
    out = []
    for j in _protecting_jobs(state, im):
        if j in state.get("backrest_jobs", []):       # (Backrest plans were never made by it)
            continue
        srcs = j.get("sources") or ([j["source"]] if j.get("source") else [])
        if any(os.path.isfile(x) for x in srcs):
            out.append(j)
    return out


def _restore_help(app):
    """The restore steps, for the Immich found here (looked for off the screen's thread)."""
    app.set_status("📸 Looking for Immich…")

    def look():
        try:
            im = find_immich(BM)
        except Exception:  # noqa: BLE001
            im = None
        text = restore_text(im)
        app.call_from_thread(app._show_text, "♻️ Putting Immich back", text)
    BM.threading.Thread(target=look, daemon=True).start()


def _repair(app):
    app.set_status("📸 Looking for Immich…")
    BM.threading.Thread(target=_repair_found, args=(app,), daemon=True).start()


def _repair_found(app):
    im = find_immich(BM)
    app.call_from_thread(_repair_with, app, im)


def _repair_with(app, im):
    """🔧 Repair my Immich backup: folders only (its folder holds the compose file and .env), the live database and
    remade pictures left out, no dump = no backup, the dump run with the tool Immich runs under; the .sync markers
    put in (with sudo where the folders are root's); then the job's files written again."""
    import os
    if not im:
        app._result("🔧 Repair my Immich backup", False, _not_found("Immich isn't running here — start it, then try again "
                    "(its folders are read from the running Immich)."))
        return
    broken = _broken_jobs(app.state, im)
    if not broken:
        app._result("🔧 Repair my Immich backup", True, "Nothing to repair: your Immich backup is set up right.")
        return
    pre = backup_preset(BM, im)
    odd = [j for j in broken if j not in app.state.get("restic_jobs", []) and j.get("engine") != "borg"]
    if odd:
        app._result("🔧 Repair my Immich backup", False, ", ".join(str(j.get("name")) for j in odd) + " uses "
                    f"{odd[0].get('engine', '?')}, which can't leave Immich's live database folder out. Remove it "
                    "and use 📸 Protect my Immich again (with restic or borg).")
        return
    if not app._fb_root_markers(pre["sources"]):
        return
    notes = []
    for src in pre["sources"]:
        ok, err = BM.ensure_sync_marker(src)
        if not ok:
            notes.append(f"⚠️ .sync marker for {src}: {err}")
    mine = lambda st: (st.get("type") in ("postgres", "command") and  # noqa: E731 — the steps it made itself
                       (im.get("db") and im["db"] in str(st.get("container", "")) or
                        "immich" in str(st.get("label", "")).lower()))
    dropped: list = []
    for j in broken:
        restic = j in app.state.get("restic_jobs", [])
        # (merged, never replaced: the job's other folders and other steps stay as you set them)
        old_src = j.get("sources") or ([j["source"]] if j.get("source") else [])
        inside = lambda x: any(x.rstrip("/") == n.rstrip("/") or x.startswith(n.rstrip("/") + "/")  # noqa: E731
                               for n in pre["sources"])
        dropped += [x for x in old_src if os.path.isfile(x) and not inside(x)]
        # (the job's other folders stay; the old photo subfolders go — they're inside Immich's folder now, which
        # holds them: a folder saved twice is refused, and theirs never got a .sync marker)
        srcs = [x for x in old_src if not os.path.isfile(x) and not inside(x)]
        srcs = list(pre["sources"]) + srcs
        j["sources"], j["source"] = srcs, srcs[0]
        old = BM.excl_list(j.get("excludes", ""))
        skip = [BM.path_as_exclude("restic" if restic else j.get("engine", "restic"), x, next(
            (s for s in srcs if x.startswith(s.rstrip("/") + "/")), "")) for x in pre["excludes"]]
        j["excludes"] = BM.excl_text(old + [x for x in skip if x not in old])
        j["pre_steps"] = [st for st in j.get("pre_steps") or [] if not mine(st)] + list(pre["pre_steps"])
        j["pre_strict"] = True
        ok, msg = (BM.generate_restic_backup_files(j, app.state) if restic else
                   BM.generate_engine_backup_files(j, app.state))
        if not ok:
            notes.append(f"⚠️ {j.get('name')}: {msg}")
        ok_h, msg_h = BM.install_pre_hook("restic" if restic else j.get("engine", "restic"), j)
        if not ok_h:
            notes.append(f"⚠️ {j.get('name')}: {msg_h}")
    BM.save_state(app.state)
    BM.log_activity("Immich", "Repaired: " + ", ".join(str(j.get("name")) for j in broken))
    app._result("🔧 Repair my Immich backup", not notes,
                "Repaired: " + ", ".join(str(j.get("name")) for j in broken) + ".\n\nThe compose file and .env "
                "are now backed up with Immich's folder; also:\n" + "\n".join(f"  {x}" for x in pre["sources"]) +
                "\n\nIf a step before the backup fails (the database dump), the backup now stops and says so — "
                "photos without their database can't be put back.\n\nRun it once now (Enter on the job › ▶) to "
                "check it works." + ("\n\nSingle files are no longer in it (backups take folders) — add their "
                                     "folder if you need them:\n" + "\n".join(f"  {x}" for x in dropped)
                                     if dropped else "") + ("\n\n" + "\n".join(notes) if notes else ""))


def _age(seconds: float) -> str:
    m = int(seconds // 60)
    return f"{m} min ago" if m < 120 else f"{m // 60} h ago" if m < 48 * 60 else f"{m // 1440} days ago"


def page(app) -> dict:
    """🧩 Add-ons › Immich: how it's doing — running, its version, where its photos are, which backup protects it and
    how fresh its last database dump is. (Runs in the background; the app draws it.)"""
    import os
    import time
    im = find_immich(BM)
    acts = actions(app)
    if not im:
        return {"title": "📸 Immich", "intro": _not_found("No running Immich found here (Docker or Podman). Set one up, or start "
                "yours and press 🔄 Refresh."), "columns": ["What", "State"],
                "rows": [["Immich", "✗ not running here" if not couldnt_ask() else "? couldn't ask"]], "actions": acts}
    dumps = os.path.join(str(BM.Path.home()), "immich-db-dumps")
    ver = ""
    try:
        with open(os.path.join(dumps, "immich-version.txt"), encoding="utf-8") as fh:
            ver = " ".join(fh.read().split())[:120]
    except OSError:
        pass
    newest = max((os.path.getmtime(os.path.join(dumps, f)) for f in (os.listdir(dumps) if os.path.isdir(dumps) else [])
                  if f.endswith((".sql", ".sql.gz", ".gz"))), default=0)
    jobs = _protecting_jobs(app.state, im)
    broken = _broken_jobs(app.state, im)
    age = time.time() - newest if newest else None
    fresh = ("✗ never — no backup has run yet" if age is None else
             f"{'✓' if age < 2 * 86400 else '⚠️'} {_age(age)}" + ("" if age < 2 * 86400 else " — more than two days"))
    free = ""
    if im["upload"] and os.path.isdir(im["upload"]):
        st = os.statvfs(im["upload"])
        free = f" — {st.f_bavail * st.f_frsize / 1e9:.0f} GB free there"
    rows = [
        ["Immich", f"✓ running ({im['cli']}: {im['server']})", im["image"]],
        ["Database", f"✓ {im['db']}" if im["db"] else "⚠️ its database container wasn't found", im["db_data"]],
        ["Photos", im["upload"] or "⚠️ UPLOAD_LOCATION not found in .env", free.lstrip(" —")],
        ["Protected by", ("⚠️ " if broken else "") + ", ".join(str(j.get("name", "?")) for j in jobs) if jobs else
         "✗ no backup dumps its database",
         "⚠️ made by an older version: it can't work — 🔧 Repair my Immich backup" if broken else
         "" if jobs else "📸 Protect my Immich"],
        ["Last database dump", fresh, dumps],
        ["Version in the backup", ver or "— (written at the next backup)", "a dump goes back into this version only"],
        ["Folder", im["dir"] or "?", "docker-compose.yml and .env"],
    ]

    def row_actions(i: int) -> list:
        what = rows[i][0]
        if what in ("Protected by", "Last database dump") or what == "Database":
            return [a for a in acts if a[0].startswith(("🔧", "📸"))] + [a for a in acts if a[0].startswith("♻️")]
        if what == "Version in the backup":
            return [a for a in acts if a[0].startswith("♻️")]
        return [a for a in acts if a[0].startswith(("📸", "❓"))]
    return {"title": "📸 Immich", "intro": "Your Immich and its backup. Its photos can only be put back together with "
            "its database, so a backup must dump the database first.", "columns": ["What", "State", "Details"],
            "rows": rows, "row_actions": row_actions, "actions": acts}


def contributes(app, where: dict) -> list:
    """Immich where it belongs elsewhere in the app: the Docker page (set one up; on an Immich row: protect it, its
    page) and the backup jobs page. Quick, no commands — it's asked each time one of those menus opens."""
    if where["view"] == "view-docker":
        if where["place"] == "page":
            return [("🚀 Set up a new Immich here", lambda: _deploy(app))]
        if where["table"] in ("cm-docker-st", "cm-docker-ct") and any("immich" in c.lower() for c in where["cells"]):
            return [("📸 Protect this Immich (its database and photos)", lambda: _protect(app)),
                    ("📊 Its status page", lambda: app._addon_open("official:immich"))]
    if where["view"] == "view-restic" and where["place"] == "page":
        return [("📸 Protect my Immich (its database first, then its photos)", lambda: _protect(app))]
    return []


def doctor_rows(state: dict) -> list:
    """The Setup Doctor: a running Immich with no job that dumps its database first."""
    im = find_immich(BM)
    if not im:
        # (said only where a job here dumps an Immich's database: on any other computer it says nothing)
        mine = [j for j in state.get("restic_jobs", []) + state.get("backup_jobs", []) for st in j.get("pre_steps") or []
                if "immich" in str(st.get("label") or "").lower()]
        return [{"sev": "ℹ️", "job": "Immich", "problem": "Couldn't ask which containers run here, so Immich's backup isn't checked now "
                 f"({couldnt_ask()[:200]})", "fix": "Is docker / podman running? Look again later", "kind": "all", "ref": {},
                 "action": ""}] if mine and couldnt_ask() else []
    if _broken_jobs(state, im):
        return [{"sev": "❌", "job": "Immich", "problem": "Immich's backup was made by an older version and fails at "
                 "every run — nothing of Immich is being backed up", "fix": "🧩 Add-ons › Immich (photos) › 🔧 Repair "
                 "my Immich backup", "kind": "all", "ref": {}, "action": ""}]
    jobs = _protecting_jobs(state, im)
    if jobs:
        # (any job counts: they may be backed up by one of their own)
        have = [s.rstrip("/") for j in state.get("restic_jobs", []) + state.get("backup_jobs", []) + state.get("backrest_jobs", [])
                for s in BM.job_sources(j) + list(BM.br_live_paths(j) if j in state.get("backrest_jobs", []) else [])]
        left = [x for x in im.get("external") or [] if not any((x + "/").startswith(h + "/") for h in have)]
        return [{"sev": "⚠️", "job": "Immich", "problem": "These photo folders of Immich aren't in any backup: "
                 + ", ".join(left), "fix": f"Enter on the job '{jobs[0].get('name', '?')}' › ✏️ Edit › add them to its folders",
                 "kind": "all", "ref": {}, "action": ""}] if left else []
    return [{"sev": "⚠️", "job": "Immich", "problem": "Immich runs here, but no backup dumps its database (its photos "
             "can't be put back without it)", "fix": "🧩 Add-ons › Immich (photos) › 📸 Protect my Immich",
             "kind": "all", "ref": {}, "action": ""}]


BM = bm   # noqa: F821 — `bm` is given to every plugin by the loader
