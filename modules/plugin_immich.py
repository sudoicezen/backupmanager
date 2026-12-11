"""backupmanager plugin: Immich (photos) — back it up the way Immich's own docs say, and how to put it back.

This is the reference plugin (see PLUGINS.md): it uses only `bm` (the app's building blocks) and the plugin contract —
PLUGIN, actions(app), doctor_rows(state). Immich's docs (docs.immich.app › Administration › Backup and Restore):
back up the database AND the files together — Immich keeps the file paths in its database and doesn't rescan the
library; the files that matter are UPLOAD_LOCATION's library/, upload/ and profile/ (thumbs/ and encoded-video/ are
made again from them); a database dump must be restored into the same Immich version it came from.
"""

PLUGIN = {
    "id": "immich",
    "title": "Immich (photos)",
    "version": "1",
    "api": 1,
    "about": "Finds your running Immich, backs up its database (a dump before every backup) together with the "
             "photo folders that matter, its .env and compose file, and the Immich version — and explains how to "
             "put it back.",
}

IMAGE_SERVER = "immich-app/immich-server"


_CACHE: dict = {}


def _containers(bm) -> list[dict]:
    """Running containers with their image and compose labels — docker AND podman (`inspect`: labels as JSON, not
    the comma-joined text `ps` gives). Cached for a minute (the Setup Doctor asks often)."""
    import json
    import time
    if _CACHE.get("t", 0) > time.time() - 60:
        return _CACHE["rows"]
    rows = []
    for cli in ("docker", "podman"):
        if not bm.shutil.which(cli):
            continue
        rc, ids = bm._run_quiet([cli, "ps", "-q"], timeout=10)
        if rc != 0 or not ids.split():
            continue
        rc, out = bm._run_quiet([cli, "inspect", *ids.split()], timeout=15)
        try:
            data = json.loads(out) if rc == 0 else []
        except ValueError:
            data = []
        for c in data:
            cfg = c.get("Config") or {}
            rows.append({"cli": cli, "name": (c.get("Name") or "").lstrip("/"), "image": cfg.get("Image") or "",
                         "labels": cfg.get("Labels") or {}})
    _CACHE.update(t=time.time(), rows=rows)
    return rows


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
            "files": files}


def backup_preset(bm, im: dict) -> dict:
    """What the first-backup guide makes for Immich: the folders that matter, and the steps before each backup."""
    import os
    dumps = os.path.join(str(bm.Path.home()), "immich-db-dumps")
    keep = [os.path.join(im["upload"], d) for d in ("library", "upload", "profile", "backups")
            if os.path.isdir(os.path.join(im["upload"], d))] or [im["upload"]]
    files = [f for f in im["files"] + [os.path.join(im["dir"], ".env")] if f and os.path.isfile(f)]
    q = bm.shlex.quote
    vf = q(os.path.join(dumps, "immich-version.txt"))
    return {
        "title": "Immich",
        "name": "immich",
        "sources": keep + files + [dumps],
        "note": "Immich: its database (dumped before every backup), the photo folders that matter, its .env and "
                "compose file, and which Immich version made them.",
        "pre_steps": [
            {"type": "postgres", "container": im["db"], "folder": dumps, "user": im["db_user"], "keep": 7,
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
        app._result("📸 Immich", False, "No running Immich found (a container from immich-app/immich-server). Start "
                    "it, and make sure you can run docker / podman as yourself (the docker group), then try again.")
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


def actions(app) -> list:
    return [("📸 Protect my Immich — its database and photos, backed up together", lambda: _protect(app)),
            ("♻️ How to put Immich back from a backup", lambda: app._show_text("♻️ Putting Immich back",
                                                                                 restore_text(find_immich(BM)))),
            ("❓ What gets backed up, and why", lambda: app._show_text("📸 Immich", __doc__))]


def doctor_rows(state: dict) -> list:
    """The Setup Doctor: a running Immich with no job that dumps its database first."""
    im = find_immich(BM)
    if not im:
        return []
    jobs = state.get("restic_jobs", []) + state.get("backup_jobs", []) + state.get("backrest_jobs", [])
    if any(st.get("type") in ("postgres", "command") and (im.get("db") and im["db"] in str(st.get("container", "")) or
                                                          "immich" in str(st.get("label", "")).lower())
           for j in jobs for st in j.get("pre_steps") or []):
        return []
    return [{"sev": "⚠️", "job": "Immich", "problem": "Immich runs here, but no backup dumps its database (its photos "
             "can't be put back without it)", "fix": "🧩 Plugins › 🧩 Your Own Plugins › Immich › 📸 Protect my Immich",
             "kind": "all", "ref": {}, "action": ""}]


BM = bm   # noqa: F821 — `bm` is given to every plugin by the loader
